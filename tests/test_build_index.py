"""scripts/build_index.py builds a loadable index from collection.parquet."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from patentscout.config import Config
from patentscout.state import PatentRecord
from patentscout.tools.retrieval import Retriever
from scripts.build_index import build_index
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
        "bm25.pkl",
        "semantic.faiss",
    }

    loaded = Retriever.load(config, embedder=fake_embedder)
    query, cutoff = "fake battery charging", date(2021, 1, 1)
    assert loaded.combined_search(query, cutoff, 20) == fixture_retriever.combined_search(
        query, cutoff, 20
    )
