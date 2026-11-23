"""scripts/build_index.py builds a loadable index from collection.parquet."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pyarrow as pa
import pytest
import pyarrow.parquet as pq

from patentscout.config import Config
from patentscout.state import PatentRecord
from patentscout.tools import retrieval
from patentscout.tools.retrieval import Retriever
from scripts.build_index import VECTOR_CACHE_FILE, build_index
from tests.conftest import fake_embedder


def test_build_index_writes_loadable_index(
    tmp_path: Path, collection: list[PatentRecord], fixture_retriever: Retriever
) -> None:
    """Index files land in DATA_DIR/index and search like the in-memory index."""
    config = replace(Config(), data_dir=tmp_path)
    source = tmp_path / "collection.parquet"
    pq.write_table(pa.Table.from_pylist([p.model_dump() for p in collection]), source)

    index = build_index(source, tmp_path / "index", fake_embedder, config.embedding_model)
    assert len(index.patent_ids) == 12
    assert {f.name for f in (tmp_path / "index").iterdir()} == {
        "meta.json",
        "keyword.npz",
        "semantic.faiss",
    }

    loaded = Retriever.load(config, embedder=fake_embedder)
    query, cutoff = "fake battery charging", date(2021, 1, 1)
    assert loaded.combined_search(query, cutoff, 20) == fixture_retriever.combined_search(
        query, cutoff, 20
    )


def test_failed_build_keeps_embeddings_and_rerun_reuses_them(
    tmp_path: Path, collection: list[PatentRecord], monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the keyword step fails, the next run reuses saved embeddings, then cleans up."""
    source = tmp_path / "collection.parquet"
    pq.write_table(pa.Table.from_pylist([p.model_dump() for p in collection]), source)
    out = tmp_path / "index"

    def fail(texts: object) -> None:
        raise MemoryError("simulated")

    with monkeypatch.context() as patch:
        patch.setattr(retrieval.KeywordIndex, "build", classmethod(lambda cls, t: fail(t)))
        with pytest.raises(MemoryError):
            build_index(source, out, fake_embedder, "m")
    assert (out / VECTOR_CACHE_FILE).exists()

    def refuse(texts: list[str]) -> np.ndarray:
        raise AssertionError("embeddings should be reused, not recomputed")

    index = build_index(source, out, refuse, "m")
    assert len(index.patent_ids) == 12
    assert not (out / VECTOR_CACHE_FILE).exists()


def test_embedding_cache_ignored_for_another_model(
    tmp_path: Path, collection: list[PatentRecord]
) -> None:
    """Saved embeddings from a different model are not reused."""
    source = tmp_path / "collection.parquet"
    pq.write_table(pa.Table.from_pylist([p.model_dump() for p in collection]), source)
    out = tmp_path / "index"
    out.mkdir()
    np.savez(
        out / VECTOR_CACHE_FILE,
        patent_ids=np.array([p.patent_id for p in collection]),
        model=np.array("old/model"),
        vectors=np.zeros((12, 8), np.float32),
    )
    calls: list[int] = []

    def counting(texts: list[str]) -> np.ndarray:
        calls.append(len(texts))
        return fake_embedder(texts)

    build_index(source, out, counting, "m")
    assert calls == [12]
