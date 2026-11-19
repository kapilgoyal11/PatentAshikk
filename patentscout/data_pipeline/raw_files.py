"""Read the downloaded bulk files without assuming their names. Owner: Albarrak.

The PatentsView bulk downloads are tab-separated tables, usually zipped.
These helpers list the tables in a folder and stream them in chunks with
pyarrow, so a multi-gigabyte file never has to fit in memory. Every value is
read as text; callers convert dates and numbers themselves and count what
fails. Rows with the wrong number of fields are skipped and counted, never
silently dropped and never fatal.
"""

from __future__ import annotations

import io
import logging
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv

logger = logging.getLogger(__name__)

# Recognised table suffixes and the separator each one uses.
_SEPARATORS = {
    ".tsv": "\t",
    ".tsv.zip": "\t",
    ".csv": ",",
    ".csv.zip": ",",
}

DEFAULT_BLOCK_BYTES = 64 << 20  # bytes per streamed block (about 64 MB)


@dataclass
class BadRows:
    """Running count of rows skipped because they had the wrong number of fields."""

    count: int = 0

    def handle(self, _row: object) -> str:
        """pyarrow invalid-row handler: count the row and skip it."""
        self.count += 1
        return "skip"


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


def _separator(path: Path) -> str:
    """Return the field separator for a table file."""
    suffix = table_suffix(path)
    if suffix is None:
        raise ValueError(f"Not a recognised table file: {path}")
    return _SEPARATORS[suffix]


@contextmanager
def _open_binary(path: Path) -> Iterator[BinaryIO]:
    """Open a table file for reading bytes, unzipping a single-member archive."""
    if path.name.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as archive:
            members = [m for m in archive.namelist() if not m.endswith("/")]
            if len(members) != 1:
                raise ValueError(f"{path.name}: expected one file inside, found {members}")
            with archive.open(members[0]) as handle:
                yield handle
    else:
        with open(path, "rb") as handle:
            yield handle


def read_columns(path: Path) -> list[str]:
    """Return the column names in the header of a table file."""
    with _open_binary(path) as handle:
        first_line = io.TextIOWrapper(handle, encoding="utf-8", errors="replace").readline()
    return [name.strip().strip('"') for name in first_line.rstrip("\r\n").split(_separator(path))]


def iter_chunks(
    path: Path,
    usecols: list[str] | None = None,
    bad_rows: BadRows | None = None,
    block_bytes: int = DEFAULT_BLOCK_BYTES,
) -> Iterator[pd.DataFrame]:
    """Yield a table as pandas chunks of text columns, optionally only `usecols`."""
    columns = read_columns(path)
    wanted = columns if usecols is None else usecols
    missing = sorted(set(wanted) - set(columns))
    if missing:
        raise KeyError(f"{path.name} has no column(s) {missing}")
    counter = bad_rows if bad_rows is not None else BadRows()
    with _open_binary(path) as handle:
        reader = pacsv.open_csv(
            handle,
            read_options=pacsv.ReadOptions(block_size=block_bytes),
            parse_options=pacsv.ParseOptions(
                delimiter=_separator(path),
                newlines_in_values=True,
                invalid_row_handler=counter.handle,
            ),
            convert_options=pacsv.ConvertOptions(
                include_columns=wanted,
                column_types={name: pa.string() for name in wanted},
                strings_can_be_null=False,
                quoted_strings_can_be_null=False,
            ),
        )
        try:
            for batch in reader:
                yield batch.to_pandas()
        finally:
            # Stop pyarrow's read-ahead thread before the file closes; a caller
            # that stops early would otherwise deadlock on exit.
            reader.close()
    if counter.count:
        logger.warning("%s: skipped %d malformed row(s)", path.name, counter.count)
