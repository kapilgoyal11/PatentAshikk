"""Build the battery patent collection from the PatentsView bulk files. Owner: Albarrak.

This script downloads nothing. Download the files listed by --list-files
from the USPTO Open Data Portal (USPTO.gov sign-in required), keep them
zipped, and put them in the raw folder. Then:

    python scripts/build_collection.py [--raw-dir DIR] [--data-dir DIR]

Defaults: raw folder DATA_DIR/raw, outputs to DATA_DIR (both from .env),
candidate lists to testcases/candidates/. See docs/data_sources.md.
"""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from patentscout.config import load_config  # noqa: E402
from patentscout.data_pipeline import sources  # noqa: E402
from patentscout.data_pipeline.build import build  # noqa: E402


def _git_commit() -> str:
    """The current git commit, or '' outside a git checkout."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return ""
    return result.stdout.strip()


def _print_expected(raw_dir: Path) -> None:
    """List every file the build reads and where to get it."""
    print(f"Raw folder: {raw_dir}")
    print("The build reads these files (keep them zipped):")
    for table in sources.CORE_TABLES:
        print(f"  - {table.file:36} {table.purpose}\n      {table.dataset[1]}: {table.url}")
    claims = sources.claims_table(2001)
    print(
        "  - g_claims_<year>.tsv.zip, one per grant year from 2001 to the latest release\n"
        f"      {claims.dataset[1]}: {claims.url}"
    )


def main(argv: list[str] | None = None) -> int:
    """Check the raw files, run the build, and print the summary."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--raw-dir", help="Downloaded bulk files (default DATA_DIR/raw)")
    parser.add_argument("--data-dir", help="Where outputs go (default DATA_DIR)")
    parser.add_argument(
        "--candidates-dir",
        default=str(REPO_ROOT / "testcases" / "candidates"),
        help="Where the per-domain candidate CSVs go",
    )
    parser.add_argument("--list-files", action="store_true", help="Only list the expected files")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    data_dir = Path(args.data_dir) if args.data_dir else load_config().data_dir
    raw_dir = Path(args.raw_dir) if args.raw_dir else data_dir / "raw"
    if args.list_files:
        _print_expected(raw_dir)
        return 0

    started = time.monotonic()
    try:
        result = build(raw_dir, data_dir, Path(args.candidates_dir), git_commit=_git_commit())
    except FileNotFoundError as error:
        print(error)
        return 1
    collection = result.manifest["collection"]
    print(f"\nBuilt in {(time.monotonic() - started) / 60:.1f} min")
    print(f"Patents: {collection['patents']:,}  claims: {collection['claims']:,}")
    print(f"By class: {collection['patents_by_class']}")
    print(f"By domain: {collection['patents_by_domain']}")
    print(f"Excluded: {result.manifest['excluded']}")
    print(f"Candidates: {result.candidates}")
    print(f"Outputs and manifest in {data_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
