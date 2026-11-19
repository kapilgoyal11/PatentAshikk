"""Build the BM25 and FAISS indexes from collection.parquet. Owner: Kapil.

Usage (on your own machine, after Albarrak's collection is in DATA_DIR):
    python scripts/build_index.py
    python scripts/build_index.py --collection path/to/collection.parquet --out path/to/index

Reads DATA_DIR/collection.parquet (one PatentRecord per row), embeds title,
abstract and first independent claim with the local model from config (D7),
and writes DATA_DIR/index/. The first run downloads the embedding model.
Nothing here goes in git (CLAUDE.md section 9).
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from patentscout.config import load_config  # noqa: E402
from patentscout.tools.retrieval import (  # noqa: E402
    COLLECTION_FILE,
    Embedder,
    SearchIndex,
    index_dir,
    load_collection,
    sentence_transformer_embedder,
)


def build_index(
    collection_path: Path, out_dir: Path, embedder: Embedder, embedding_model: str
) -> SearchIndex:
    """Build both indexes from the collection file and save them to `out_dir`."""
    patents = load_collection(collection_path)
    index = SearchIndex.build(patents, embedder, embedding_model)
    index.save(out_dir)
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
