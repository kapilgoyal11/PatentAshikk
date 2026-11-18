"""Read the downloaded bulk files without assuming their names. Owner: Albarrak.

The PatentsView bulk downloads are tab-separated tables, usually zipped.
These helpers list the tables in a folder and read them in chunks, so a
multi-gigabyte file never has to fit in memory. Every value is read as text;
callers convert dates and numbers themselves and count what fails.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

# Recognised table suffixes and the separator each one uses.
_SEPARATORS = {
    ".tsv": "\t",
    ".tsv.zip": "\t",
    ".tsv.gz": "\t",
    ".csv": ",",
    ".csv.zip": ",",
    ".csv.gz": ",",
}

DEFAULT_CHUNK_ROWS = 500_000


def table_suffix(path: Path) -> str | None:
    """Return the recognised table suffix of `path`, or None if it is not a table."""
    name = path.name.lower()
    for suffix in sorted(_SEPARATORS, key=len, reverse=True):
        if name.endswith(suffix):
            return suffix
    return None


def table_name(path: Path) -> str:
    """Return the file name without its table suffix (g_patent.tsv.zip -> g_patent)."""
    suffix = table_suffix(path)
    return path.name[: -len(suffix)] if suffix else path.name


def list_tables(raw_dir: Path) -> list[Path]:
    """List every table file directly inside `raw_dir`, sorted by name."""
    if not raw_dir.is_dir():
        raise FileNotFoundError(f"Raw data folder not found: {raw_dir}")
    return sorted(p for p in raw_dir.iterdir() if p.is_file() and table_suffix(p))


def _read_kwargs(path: Path) -> dict[str, object]:
    """Shared pandas options: text everywhere, no NA guessing, skip broken lines."""
    suffix = table_suffix(path)
    if suffix is None:
        raise ValueError(f"Not a recognised table file: {path}")
    return {
        "sep": _SEPARATORS[suffix],
        "dtype": str,
        "keep_default_na": False,
        "on_bad_lines": "skip",
        "encoding": "utf-8",
        "encoding_errors": "replace",
    }


def read_columns(path: Path) -> list[str]:
    """Return the column names in the header of a table file."""
    header = pd.read_csv(path, nrows=0, **_read_kwargs(path))
    return [str(column) for column in header.columns]


def iter_chunks(
    path: Path,
    usecols: list[str] | None = None,
    chunk_rows: int = DEFAULT_CHUNK_ROWS,
) -> Iterator[pd.DataFrame]:
    """Yield a table in chunks of text columns, optionally only `usecols`."""
    if usecols is not None:
        missing = sorted(set(usecols) - set(read_columns(path)))
        if missing:
            raise KeyError(f"{path.name} has no column(s) {missing}")
    reader = pd.read_csv(path, usecols=usecols, chunksize=chunk_rows, **_read_kwargs(path))
    with reader:
        yield from reader
