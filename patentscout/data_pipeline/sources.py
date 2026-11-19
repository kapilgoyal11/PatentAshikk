"""Which bulk files the build reads, which columns, and where to get them. Owner: Albarrak.

File and column names below were read from the downloaded files in Step A
(scripts/inspect_bulk_files.py on the 2026-04-10 PatentsView release); they
are not guessed. Nothing here downloads anything: the build only checks the
files are present and prints where to get any that are missing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

PORTAL = "https://data.uspto.gov/bulkdata/datasets"
GRANTED = ("PVGPATDIS", "PatentsView Granted Patent Disambiguated Data")
LONG_TEXT = ("PVGPATTXT", "PatentsView Granted Patent Long Text Data")

EXAMINER_CATEGORY = "cited by examiner"  # value of citation_category (Step A)
UTILITY_TYPE = "utility"  # value of g_patent.patent_type
WITHDRAWN_FLAG = "1"  # value of g_patent.withdrawn for a withdrawn patent


@dataclass(frozen=True)
class SourceTable:
    """One bulk file the build reads."""

    file: str
    dataset: tuple[str, str]
    columns: tuple[str, ...]
    purpose: str

    @property
    def url(self) -> str:
        """The portal page that lists this file."""
        return f"{PORTAL}/{self.dataset[0].lower()}"


PATENT = SourceTable(
    "g_patent.tsv.zip",
    GRANTED,
    ("patent_id", "patent_type", "patent_date", "patent_title", "withdrawn"),
    "title, grant date, patent type",
)
ABSTRACT = SourceTable(
    "g_patent_abstract.tsv.zip", GRANTED, ("patent_id", "patent_abstract"), "abstract"
)
APPLICATION = SourceTable(
    "g_application.tsv.zip", GRANTED, ("patent_id", "filing_date"), "filing date"
)
CPC = SourceTable(
    "g_cpc_current.tsv.zip", GRANTED, ("patent_id", "cpc_group"), "current CPC codes (D1, D5)"
)
US_PATENT_CITATION = SourceTable(
    "g_us_patent_citation.tsv.zip",
    GRANTED,
    ("patent_id", "citation_patent_id", "citation_category"),
    "citations to granted U.S. patents, with examiner/applicant category (D3)",
)
US_APPLICATION_CITATION = SourceTable(
    "g_us_application_citation.tsv.zip",
    GRANTED,
    ("patent_id", "citation_category"),
    "citations to U.S. applications: excluded, counted (D3)",
)
FOREIGN_CITATION = SourceTable(
    "g_foreign_citation.tsv.zip",
    GRANTED,
    ("patent_id", "citation_category"),
    "citations to foreign patents: excluded, counted (D3)",
)
OTHER_REFERENCE = SourceTable(
    "g_other_reference.tsv.zip",
    GRANTED,
    ("patent_id",),
    "papers and other references (no category column): excluded, counted (D3)",
)
CORE_TABLES = (
    PATENT,
    ABSTRACT,
    APPLICATION,
    CPC,
    US_PATENT_CITATION,
    US_APPLICATION_CITATION,
    FOREIGN_CITATION,
    OTHER_REFERENCE,
)
CLAIM_COLUMNS = ("patent_id", "claim_sequence", "claim_number", "claim_text")


def claims_table(year: int) -> SourceTable:
    """The claims file for patents granted in `year`."""
    return SourceTable(f"g_claims_{year}.tsv.zip", LONG_TEXT, CLAIM_COLUMNS, f"claims, {year}")


def missing_files(raw_dir: Path, tables: list[SourceTable] | tuple[SourceTable, ...]) -> list[SourceTable]:
    """Return the tables whose file is not in `raw_dir`."""
    return [table for table in tables if not (raw_dir / table.file).is_file()]


def describe_missing(raw_dir: Path, missing: list[SourceTable]) -> str:
    """Human-readable list of missing files and the portal page for each."""
    lines = [f"Missing {len(missing)} file(s) in {raw_dir}:"]
    for table in missing:
        lines.append(f"  - {table.file}  ({table.purpose})")
        lines.append(f"      from '{table.dataset[1]}': {table.url}")
    lines.append("The portal needs a USPTO.gov sign-in. Save the files unchanged (still zipped).")
    return "\n".join(lines)
