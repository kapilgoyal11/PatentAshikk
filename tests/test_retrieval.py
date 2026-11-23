"""Retrieval tests: date cutoff, ranking, fusion, index files, embedder plumbing."""

from __future__ import annotations

import math
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import ModuleType

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from patentscout.config import Config
from patentscout.state import Claim, PatentRecord
from patentscout.tools.retrieval import (
    KEYWORD_FILE,
    IndexMismatchError,
    KeywordIndex,
    Retriever,
    SearchIndex,
    embedding_text,
    first_independent_claim,
    keyword_text,
    load_collection,
    reciprocal_rank_fusion,
    sentence_transformer_embedder,
)
from tests.conftest import fake_embedder

CUTOFF = date(2021, 1, 1)
LATE_IDS = {"FIX0011", "FIX0012"}
QUERY = "fake battery charging cathode implanted battery pad"


def _methods(retriever: Retriever):
    """All three search methods."""
    return (retriever.keyword_search, retriever.semantic_search, retriever.combined_search)


def test_date_filter_never_leaks_late_patents(
    fixture_retriever: Retriever, collection: list[PatentRecord]
) -> None:
    """No method returns a patent filed on or after the cutoff (rule 6.2)."""
    assert {p.patent_id for p in collection if p.filing_date >= CUTOFF} == LATE_IDS
    for method in _methods(fixture_retriever):
        results = method(QUERY, CUTOFF, 20)
        assert results, f"{method.__name__} found nothing"
        assert LATE_IDS.isdisjoint(c.patent_id for c in results)


def test_late_patents_are_found_without_the_cutoff(fixture_retriever: Retriever) -> None:
    """The late fixtures are real matches, so excluding them proves the filter works."""
    found = {c.patent_id for c in fixture_retriever.combined_search(QUERY, date(2030, 1, 1), 20)}
    assert LATE_IDS <= found


def test_patent_filed_on_cutoff_day_is_excluded(fixture_retriever: Retriever) -> None:
    """Filed exactly on the cutoff date means excluded: strictly before only."""
    for method in _methods(fixture_retriever):
        ids = {c.patent_id for c in method("fake preheater fast charging", date(2020, 6, 1), 20)}
        assert "FIX0010" not in ids
    later = fixture_retriever.keyword_search("fake preheater fast charging", date(2020, 6, 2), 20)
    assert "FIX0010" in {c.patent_id for c in later}


def test_cutoff_before_every_patent_returns_nothing(fixture_retriever: Retriever) -> None:
    """With no eligible patents, every method returns an empty list."""
    for method in _methods(fixture_retriever):
        assert method(QUERY, date(2000, 1, 1), 20) == []


def test_ranks_sequential_scores_from_code(fixture_retriever: Retriever) -> None:
    """Ranks are 1..n, scores descend, and top_k is respected."""
    for method in _methods(fixture_retriever):
        results = method(QUERY, CUTOFF, 5)
        assert [c.rank for c in results] == list(range(1, len(results) + 1))
        assert len(results) <= 5
        assert [c.score for c in results] == sorted((c.score for c in results), reverse=True)
    methods = {c.method for c in fixture_retriever.keyword_search(QUERY, CUTOFF, 5)}
    assert methods == {"keyword"}


def test_keyword_search_drops_zero_scores(fixture_retriever: Retriever) -> None:
    """Keyword search returns only patents that share a query term."""
    assert fixture_retriever.keyword_search("zzzunmatchedword", CUTOFF, 20) == []
    assert fixture_retriever.keyword_search("", CUTOFF, 20) == []


def test_results_identical_on_rerun(collection: list[PatentRecord]) -> None:
    """Two retrievers over the same collection return identical results."""
    first = Retriever(Config(), collection, embedder=fake_embedder)
    second = Retriever(Config(), collection, embedder=fake_embedder)
    for a, b in zip(_methods(first), _methods(second)):
        assert a(QUERY, CUTOFF, 20) == b(QUERY, CUTOFF, 20)
        assert a(QUERY, CUTOFF, 20) == a(QUERY, CUTOFF, 20)


def test_reciprocal_rank_fusion_hand_computed() -> None:
    """RRF: score = sum of weight / (k + rank), ties broken by id."""
    fused = dict(reciprocal_rank_fusion([["a", "b"], ["b", "c"]], [1.0, 1.0], 60))
    assert fused["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert fused["a"] == pytest.approx(1 / 61)
    assert fused["c"] == pytest.approx(1 / 62)
    order = [pid for pid, _ in reciprocal_rank_fusion([["a", "b"], ["b", "c"]], [1.0, 1.0], 60)]
    assert order == ["b", "a", "c"]
    tied = reciprocal_rank_fusion([["y"], ["x"]], [1.0, 1.0], 60)
    assert [pid for pid, _ in tied] == ["x", "y"]


def test_combined_search_uses_config_weights(collection: list[PatentRecord]) -> None:
    """With the semantic weight at 0, combined order follows keyword order (D8)."""
    config = replace(Config(), fusion_weight_semantic=0.0)
    retriever = Retriever(config, collection, embedder=fake_embedder)
    keyword = [c.patent_id for c in retriever.keyword_search(QUERY, CUTOFF, 20)]
    combined = [c.patent_id for c in retriever.combined_search(QUERY, CUTOFF, 20)]
    assert combined[: len(keyword)] == keyword


def test_first_independent_claim_skips_dependent_claims() -> None:
    """The first claim that refers to no other claim is chosen (D7)."""
    claims = [
        Claim(number=1, text="The device of claim 2, wherein the cell is sealed."),
        Claim(number=2, text="A device comprising a sealed cell."),
    ]
    assert first_independent_claim(claims) == "A device comprising a sealed cell."
    only_dependent = [Claim(number=3, text="The method according to claims 1 and 2.")]
    assert first_independent_claim(only_dependent) == only_dependent[0].text
    assert first_independent_claim([]) == ""


def test_indexed_texts_follow_d2_and_d7(collection_by_id: dict[str, PatentRecord]) -> None:
    """Keyword text has every claim; embedded text has only the first independent claim."""
    patent = collection_by_id["FIX0001"]
    assert "preset temperature" in keyword_text(patent)
    assert "preset temperature" not in embedding_text(patent)
    assert "thermal cutoff circuit connected to a cell stack" in embedding_text(patent)


def test_build_rejects_duplicates_and_empty(collection: list[PatentRecord]) -> None:
    """An empty collection or duplicate ids cannot be indexed."""
    with pytest.raises(ValueError):
        SearchIndex.build([], fake_embedder, "m")
    with pytest.raises(ValueError):
        SearchIndex.build(collection[:2] + collection[:1], fake_embedder, "m")


def test_saved_index_loads_with_identical_results(
    tmp_path: Path, collection: list[PatentRecord], fixture_retriever: Retriever
) -> None:
    """An index saved to DATA_DIR and loaded back gives the same results."""
    config = replace(Config(), data_dir=tmp_path)
    fixture_retriever.index.save(tmp_path / "index")
    loaded = Retriever.load(config, embedder=fake_embedder)
    for a, b in zip(_methods(fixture_retriever), _methods(loaded)):
        assert a(QUERY, CUTOFF, 20) == b(QUERY, CUTOFF, 20)


def test_loaded_keyword_search_never_loads_the_embedder(
    tmp_path: Path, fixture_retriever: Retriever
) -> None:
    """Keyword search on a loaded index never calls the embedding model."""

    def refuse(texts: list[str]) -> np.ndarray:
        raise AssertionError("embedder must not be called for keyword search")

    fixture_retriever.index.save(tmp_path / "index")
    loaded = Retriever.load(replace(Config(), data_dir=tmp_path), embedder=refuse)
    assert loaded.keyword_search(QUERY, CUTOFF, 20)


def test_load_refuses_mismatched_embedding_model(
    tmp_path: Path, fixture_retriever: Retriever
) -> None:
    """An index built with another embedding model is refused, not silently used."""
    fixture_retriever.index.save(tmp_path / "index")
    config = replace(Config(), data_dir=tmp_path, embedding_model="other/model")
    with pytest.raises(IndexMismatchError):
        Retriever.load(config, embedder=fake_embedder)


def test_load_missing_index_raises(tmp_path: Path) -> None:
    """A missing index raises FileNotFoundError with a pointer to the build script."""
    with pytest.raises(FileNotFoundError, match="build_index"):
        Retriever.load(replace(Config(), data_dir=tmp_path))


def test_load_collection_roundtrip(tmp_path: Path, collection: list[PatentRecord]) -> None:
    """collection.parquet rows validate as PatentRecords; missing file raises."""
    path = tmp_path / "collection.parquet"
    pq.write_table(pa.Table.from_pylist([p.model_dump() for p in collection]), path)
    assert load_collection(path) == collection
    with pytest.raises(FileNotFoundError):
        load_collection(tmp_path / "missing.parquet")


def test_sentence_transformer_embedder_plumbing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real embedder loads the configured model and asks for normalized numpy vectors."""
    seen: dict = {}

    class FakeModel:
        def __init__(self, name: str) -> None:
            seen["name"] = name

        def encode(self, inputs, **kwargs):
            seen["kwargs"] = kwargs
            return np.ones((len(inputs), 3), dtype=np.float64)

    module = ModuleType("sentence_transformers")
    module.SentenceTransformer = FakeModel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    embed = sentence_transformer_embedder("BAAI/bge-small-en-v1.5")
    vectors = embed(["a", "b"])
    assert seen["name"] == "BAAI/bge-small-en-v1.5"
    assert seen["kwargs"]["normalize_embeddings"] is True
    assert seen["kwargs"]["convert_to_numpy"] is True
    assert vectors.dtype == np.float32 and vectors.shape == (2, 3)


def _okapi(tf: int, doc_len: int, avgdl: float, idf: float) -> float:
    """One term's Okapi BM25 contribution, written out by hand (k1 1.5, b 0.75)."""
    return idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * doc_len / avgdl))


def test_keyword_index_matches_hand_computed_bm25() -> None:
    """Scores equal the Okapi formula, including the floor on negative idf."""
    docs = ["cell cell anode", "cell cathode", "cell", "separator foil cell"]
    index = KeywordIndex.build(docs)
    avgdl = (3 + 2 + 1 + 3) / 4
    idf_anode = math.log(4 - 1 + 0.5) - math.log(1 + 0.5)
    all_idf = [
        math.log(4 - df + 0.5) - math.log(df + 0.5) for df in (4, 1, 1, 1, 1)
    ]  # cell, anode, cathode, separator, foil
    cell_idf = 0.25 * sum(all_idf) / len(all_idf)  # "cell" is in every doc: floored
    expected = [
        _okapi(2, 3, avgdl, cell_idf) + _okapi(1, 3, avgdl, idf_anode),
        _okapi(1, 2, avgdl, cell_idf),
        _okapi(1, 1, avgdl, cell_idf),
        _okapi(1, 3, avgdl, cell_idf),
    ]
    assert index.scores(["cell", "anode", "unknownword"]) == pytest.approx(expected)


def test_keyword_index_repeated_query_token_counts_twice() -> None:
    """A token repeated in the query adds its score again, as before."""
    index = KeywordIndex.build(["anode cell", "cathode cell", "separator"])
    once = index.scores(["anode"])
    assert index.scores(["anode", "anode"]) == pytest.approx(2 * once)
    assert not index.scores([]).any()


def test_keyword_index_rejects_empty_corpus() -> None:
    """No documents means no index."""
    with pytest.raises(ValueError):
        KeywordIndex.build([])


def test_keyword_index_save_load_without_pickle(tmp_path: Path) -> None:
    """The saved keyword index is plain arrays and loads back to the same scores."""
    index = KeywordIndex.build(["anode cell", "cathode cell", "separator foil", ""])
    path = tmp_path / "keyword.npz"
    index.save(path)
    with np.load(path, allow_pickle=False) as data:
        assert all(data[name].dtype != object for name in data.files)
    loaded = KeywordIndex.load(path)
    assert loaded.vocab == index.vocab
    query = ["cell", "foil", "anode"]
    assert np.array_equal(loaded.scores(query), index.scores(query))


def test_load_index_missing_keyword_file_raises(
    tmp_path: Path, fixture_retriever: Retriever
) -> None:
    """An index folder from the old format (no keyword file) asks for a rebuild."""
    fixture_retriever.index.save(tmp_path / "index")
    (tmp_path / "index" / KEYWORD_FILE).unlink()
    with pytest.raises(FileNotFoundError, match="build_index"):
        Retriever.load(replace(Config(), data_dir=tmp_path), embedder=fake_embedder)


def test_build_rejects_wrong_number_of_vectors(collection: list[PatentRecord]) -> None:
    """Reused embeddings must have one row per patent."""
    with pytest.raises(ValueError, match="one embedding per patent"):
        SearchIndex.build(collection, fake_embedder, "m", vectors=np.zeros((1, 8), np.float32))
