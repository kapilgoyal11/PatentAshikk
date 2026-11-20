"""Step A: inspect the downloaded PatentsView bulk files. Owner: Albarrak.

Run this on the files you downloaded from the USPTO Open Data Portal before
building anything. It reads names and columns from the files themselves.

1. List every table, its columns, row count and one shortened sample row
   (columns that may hold claim text are hidden):

    python scripts/inspect_bulk_files.py tables [--raw-dir DIR]

2. Share of citations in each category by grant year of the citing patent.
   Take the file and column names from the output of step 1:

    python scripts/inspect_bulk_files.py citations \\
        --citation-file FILE --citing-col COL --category-col COL \\
        --patent-file FILE --patent-id-col COL --grant-date-col COL \\
        [--raw-dir DIR] [--csv OUT.csv]

The raw folder defaults to DATA_DIR/raw (DATA_DIR comes from .env).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import pandas as pd  # noqa: E402

from patentscout.config import load_config  # noqa: E402
from patentscout.data_pipeline.inspect import (  # noqa: E402
    citation_category_shares,
    describe_table,
    grant_years,
    shares_wide,
)
from patentscout.data_pipeline.raw_files import list_tables  # noqa: E402


def _raw_dir(arg: str | None) -> Path:
    """Use --raw-dir if given, otherwise DATA_DIR/raw from config."""
    return Path(arg) if arg else load_config().data_dir / "raw"


def run_tables(raw_dir: Path) -> int:
    """Print columns, row count and a sample row for every table in raw_dir."""
    tables = list_tables(raw_dir)
    if not tables:
        print(f"No .tsv/.csv (optionally .zip) files found in {raw_dir}")
        return 1
    print(f"Raw folder: {raw_dir.resolve()}")
    print(f"{len(tables)} table file(s)\n")
    for path in tables:
        size_mb = path.stat().st_size / 1e6
        print(f"== {path.name}  ({size_mb:,.1f} MB on disk)", flush=True)
        summary = describe_table(path)
        print(f"   rows: {summary.rows:,}   malformed rows skipped: {summary.bad_rows:,}")
        for column in summary.columns:
            print(f"   - {column}: {summary.sample.get(column, '')}")
        print(flush=True)
    return 0


def run_citations(args: argparse.Namespace, raw_dir: Path) -> int:
    """Print the share of citations in each category by citing grant year."""
    print("Loading grant years from the patent table...", flush=True)
    years = grant_years(raw_dir / args.patent_file, args.patent_id_col, args.grant_date_col)
    print(f"  {len(years):,} patents\nCounting citations by category...", flush=True)
    table = citation_category_shares(
        raw_dir / args.citation_file, args.citing_col, args.category_col, years
    )
    wide = shares_wide(table)
    with pd.option_context("display.max_rows", None, "display.width", 200):
        print(wide.to_string(float_format=lambda share: f"{share:.1%}"))
    if args.csv:
        table.to_csv(args.csv, index=False)
        print(f"\nLong-format counts written to {args.csv}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run the chosen inspection."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--raw-dir", help="Folder with the downloaded files")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("tables", help="Columns and row counts of every table")
    cites = sub.add_parser("citations", help="Citation category share by grant year")
    for flag in (
        "--citation-file",
        "--citing-col",
        "--category-col",
        "--patent-file",
        "--patent-id-col",
        "--grant-date-col",
    ):
        cites.add_argument(flag, required=True)
    cites.add_argument("--csv", help="Also write the long-format counts here")
    args = parser.parse_args(argv)

    raw_dir = _raw_dir(args.raw_dir)
    if args.command == "tables":
        return run_tables(raw_dir)
    return run_citations(args, raw_dir)


if __name__ == "__main__":
    sys.exit(main())
