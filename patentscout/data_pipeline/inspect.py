"""Step A: describe the downloaded bulk files before building anything. Owner: Albarrak.

Two questions are answered from the files themselves, never from memory:
1. What tables arrived, with which columns and how many rows.
2. For the citation table, what share of citations falls in each category
   (examiner, applicant, ...) per grant year of the citing patent. The
   proposal (section 5.5) needs this confirmed for recent grants.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from patentscout.data_pipeline.raw_files import BadRows, iter_chunks, read_columns, table_name

logger = logging.getLogger(__name__)

SAMPLE_MAX_CHARS = 40
# Columns whose values are never printed: claim text must not be shown to a
# teammate who later writes a plain-English rewrite (proposal section 5.2).
_HIDDEN_COLUMN_WORDS = ("text", "claim")
HIDDEN = "[hidden]"
UNKNOWN_YEAR = "unknown"
BLANK_CATEGORY = "(blank)"


@dataclass
class TableSummary:
    """Columns, row count and one shortened sample row of a table file."""

    name: str
    file: str
    columns: list[str]
    rows: int
    bad_rows: int = 0
    sample: dict[str, str] = field(default_factory=dict)


def _sample_value(column: str, value: str) -> str:
    """Shorten a sample value, hiding any column that may hold claim text."""
    if any(word in column.lower() for word in _HIDDEN_COLUMN_WORDS):
        return HIDDEN
    value = " ".join(str(value).split())
    if len(value) > SAMPLE_MAX_CHARS:
        return value[: SAMPLE_MAX_CHARS - 3] + "..."
    return value


def describe_table(path: Path) -> TableSummary:
    """Read a table's header, count its rows and keep one shortened sample row."""
    columns = read_columns(path)
    bad = BadRows()
    rows = sum(len(chunk) for chunk in iter_chunks(path, usecols=columns[:1], bad_rows=bad))
    sample: dict[str, str] = {}
    for chunk in iter_chunks(path, block_bytes=1 << 20):
        if len(chunk):
            first = chunk.iloc[0]
            sample = {column: _sample_value(column, first[column]) for column in columns}
            break
    return TableSummary(
        name=table_name(path),
        file=path.name,
        columns=columns,
        rows=rows,
        bad_rows=bad.count,
        sample=sample,
    )


def extract_year(dates: pd.Series) -> pd.Series:
    """Pull the first four-digit year out of date strings in any layout."""
    return dates.str.extract(r"(\d{4})", expand=False)


def grant_years(patent_path: Path, id_col: str, date_col: str) -> pd.Series:
    """Map patent_id to grant year (as text) from the patent table."""
    parts = []
    for chunk in iter_chunks(patent_path, usecols=[id_col, date_col]):
        parts.append(pd.Series(extract_year(chunk[date_col]).values, index=chunk[id_col].values))
    years = pd.concat(parts) if parts else pd.Series(dtype=str)
    return years[~years.index.duplicated(keep="first")]


def citation_category_shares(
    citation_path: Path,
    citing_col: str,
    category_col: str,
    years_by_patent: pd.Series,
) -> pd.DataFrame:
    """Count citations per (citing grant year, category) and the share within each year."""
    counts: dict[tuple[str, str], int] = {}
    for chunk in iter_chunks(citation_path, usecols=[citing_col, category_col]):
        year = chunk[citing_col].map(years_by_patent).fillna(UNKNOWN_YEAR)
        category = chunk[category_col].str.strip().replace("", BLANK_CATEGORY)
        grouped = pd.DataFrame({"year": year, "category": category}).value_counts()
        for (year_value, category_value), count in grouped.items():
            key = (str(year_value), str(category_value))
            counts[key] = counts.get(key, 0) + int(count)
    table = pd.DataFrame(
        [(year, category, count) for (year, category), count in counts.items()],
        columns=["grant_year", "category", "citations"],
    )
    if table.empty:
        return table.assign(share=pd.Series(dtype=float))
    totals = table.groupby("grant_year")["citations"].transform("sum")
    table["share"] = table["citations"] / totals
    return table.sort_values(["grant_year", "category"]).reset_index(drop=True)


def shares_wide(table: pd.DataFrame) -> pd.DataFrame:
    """Pivot the shares to one row per grant year, one column per category, plus totals."""
    if table.empty:
        return table
    wide = table.pivot(index="grant_year", columns="category", values="share").fillna(0.0)
    wide.insert(0, "citations", table.groupby("grant_year")["citations"].sum())
    return wide
