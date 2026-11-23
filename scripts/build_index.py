"""Build the BM25 and FAISS indexes from collection.parquet. Owner: Kapil.

Usage (on your own machine, after Albarrak's collection is in DATA_DIR):
    python scripts/build_index.py
    python scripts/build_index.py --collection path/to/collection.parquet --out path/to/index

Reads DATA_DIR/collection.parquet (one PatentRecord per row), embeds title,
abstract and first independent claim with the local model from config (D7),
and writes DATA_DIR/index/. The first run downloads the embedding model.
Embeddings are saved to DATA_DIR/index/vectors_cache.npz as soon as they are
computed, so a run that fails later reuses them instead of embedding again;
the cache is removed once the full index is saved.
Nothing here goes in git (CLAUDE.md section 9).
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Optional

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from patentscout.config import load_config  # noqa: E402
from patentscout.state import PatentRecord  # noqa: E402
from patentscout.tools.retrieval import (  # noqa: E402
    COLLECTION_FILE,
    Embedder,
    SearchIndex,
    embedding_text,
    index_dir,
    load_collection,
    sentence_transformer_embedder,
)

VECTOR_CACHE_FILE = "vectors_cache.npz"


def cached_vectors(
    cache: Path, patents: list[PatentRecord], embedding_model: str
) -> Optional[np.ndarray]:
    """Return saved embeddings if they were made by this model for these patents."""
    if not cache.exists():
        return None
    with np.load(cache, allow_pickle=False) as saved:
        same_model = str(saved["model"]) == embedding_model
        same_ids = saved["patent_ids"].tolist() == [p.patent_id for p in patents]
        return saved["vectors"] if same_model and same_ids else None


def embed_with_cache(
    patents: list[PatentRecord], out_dir: Path, embedder: Embedder, embedding_model: str
) -> np.ndarray:
    """Embed the patents once and save the result before anything else can fail."""
    cache = out_dir / VECTOR_CACHE_FILE
    vectors = cached_vectors(cache, patents, embedding_model)
    if vectors is not None:
        print(f"Reusing saved embeddings from {cache}")
        return vectors
    vectors = np.ascontiguousarray(
        embedder([embedding_text(p) for p in patents]), dtype=np.float32
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    np.savez(
        cache,
        patent_ids=np.array([p.patent_id for p in patents]),
        model=np.array(embedding_model),
        vectors=vectors,
    )
    return vectors


def build_index(
    collection_path: Path, out_dir: Path, embedder: Embedder, embedding_model: str
) -> SearchIndex:
    """Build both indexes from the collection file and save them to `out_dir`."""
    patents = load_collection(collection_path)
    vectors = embed_with_cache(patents, out_dir, embedder, embedding_model)
    print("Building keyword index ...")
    index = SearchIndex.build(patents, embedder, embedding_model, vectors=vectors)
    index.save(out_dir)
    (out_dir / VECTOR_CACHE_FILE).unlink()
    return index


def main(argv: Optional[list[str]] = None) -> int:
    """Parse arguments, build the index, and report what was written."""
    config = load_config()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--collection",
        default=str(config.data_dir / COLLECTION_FILE),
        help="Path to collection.parquet",
    )
    parser.add_argument("--out", default=str(index_dir(config)), help="Index directory")
    args = parser.parse_args(argv)

    start = time.monotonic()
    print(f"Loading embedding model {config.embedding_model} ...")
    embedder = sentence_transformer_embedder(config.embedding_model)
    print(f"Building index from {args.collection} ...")
    index = build_index(Path(args.collection), Path(args.out), embedder, config.embedding_model)
    seconds = time.monotonic() - start
    print(
        f"Indexed {len(index.patent_ids)} patents into {args.out} "
        f"(dimension {index.vectors.d}) in {seconds:.0f} s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
