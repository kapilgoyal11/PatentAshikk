"""Step A inspection: table listing, row counts, hidden claim text, category shares."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from patentscout.data_pipeline.inspect import (
    HIDDEN,
    UNKNOWN_YEAR,
    citation_category_shares,
    describe_table,
    grant_years,
    shares_wide,
)
from patentscout.data_pipeline.raw_files import list_tables, read_columns, table_name

import scripts.inspect_bulk_files as inspect_script


def _write(path: Path, text: str) -> Path:
    """Write a small synthetic table file."""
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture()
def raw_dir(tmp_path: Path) -> Path:
    """A synthetic raw folder: a patent table, a citation table and a claims table."""
    _write(
        tmp_path / "pat.tsv",
        "pid\tgdate\n"
        "P1\t2022-03-01\n"
        "P2\t2023-05-02\n"
        "P3\t2023-07-09\n",
    )
    _write(
        tmp_path / "cites.tsv",
        "citing\tcited\tcat\n"
        "P1\tX1\tcited by examiner\n"
        "P1\tX2\tcited by applicant\n"
        "P2\tX3\tcited by examiner\n"
        "P2\tX4\tcited by examiner\n"
        "P3\tX5\tcited by applicant\n"
        "P3\tX6\t\n"
        "P9\tX7\tcited by examiner\n",
    )
    _write(
        tmp_path / "claims.tsv",
        'pid\tclaim_text\n'
        'P1\t"A secret claim sentence that must never be printed."\n',
    )
    _write(tmp_path / "README.txt", "not a table")
    return tmp_path


def test_list_tables_skips_non_tables(raw_dir: Path) -> None:
    """Only table files are listed, sorted by name."""
    assert [p.name for p in list_tables(raw_dir)] == ["cites.tsv", "claims.tsv", "pat.tsv"]


def test_list_tables_missing_folder_fails_clearly(tmp_path: Path) -> None:
    """A missing raw folder raises a clear error instead of an empty result."""
    with pytest.raises(FileNotFoundError):
        list_tables(tmp_path / "nope")


def test_table_name_strips_compound_suffix() -> None:
    """g_patent.tsv.zip is the table g_patent."""
    assert table_name(Path("g_patent.tsv.zip")) == "g_patent"


def test_zipped_tables_are_read(tmp_path: Path) -> None:
    """A zipped TSV is read like a plain one."""
    with zipfile.ZipFile(tmp_path / "pat.tsv.zip", "w") as archive:
        archive.writestr("pat.tsv", "pid\tgdate\nP1\t2022-03-01\n")
    summary = describe_table(tmp_path / "pat.tsv.zip")
    assert summary.columns == ["pid", "gdate"]
    assert summary.rows == 1


def test_describe_table_counts_rows_and_samples(raw_dir: Path) -> None:
    """Columns come from the header and every data row is counted."""
    summary = describe_table(raw_dir / "cites.tsv")
    assert summary.columns == ["citing", "cited", "cat"]
    assert summary.rows == 7
    assert summary.sample["cat"] == "cited by examiner"


def test_claim_text_is_never_sampled(raw_dir: Path) -> None:
    """Claim text columns are hidden in the sample row (fairness rule)."""
    summary = describe_table(raw_dir / "claims.tsv")
    assert summary.sample["claim_text"] == HIDDEN


def test_category_shares_by_grant_year(raw_dir: Path) -> None:
    """Shares are per citing grant year; unknown citing patents and blanks are kept."""
    years = grant_years(raw_dir / "pat.tsv", "pid", "gdate")
    table = citation_category_shares(raw_dir / "cites.tsv", "citing", "cat", years)
    rows = {(r.grant_year, r.category): (r.citations, r.share) for r in table.itertuples()}
    assert rows[("2022", "cited by examiner")] == (1, 0.5)
    assert rows[("2023", "cited by examiner")][0] == 2
    assert rows[("2023", "cited by examiner")][1] == pytest.approx(0.5)
    assert rows[("2023", "(blank)")][0] == 1
    assert rows[(UNKNOWN_YEAR, "cited by examiner")] == (1, 1.0)
    wide = shares_wide(table)
    assert wide.loc["2023", "citations"] == 4


def test_unknown_column_fails_clearly(raw_dir: Path) -> None:
    """Asking for a column the file does not have names the missing column."""
    with pytest.raises(KeyError, match="nope"):
        grant_years(raw_dir / "pat.tsv", "pid", "nope")


def test_script_runs_both_commands(raw_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The script prints every table and the citation share table."""
    assert inspect_script.main(["--raw-dir", str(raw_dir), "tables"]) == 0
    out = capsys.readouterr().out
    assert "cites.tsv" in out and "rows: 7" in out
    assert "secret claim" not in out
    code = inspect_script.main(
        [
            "--raw-dir", str(raw_dir), "citations",
            "--citation-file", "cites.tsv", "--citing-col", "citing", "--category-col", "cat",
            "--patent-file", "pat.tsv", "--patent-id-col", "pid", "--grant-date-col", "gdate",
        ]
    )
    assert code == 0
    assert "cited by examiner" in capsys.readouterr().out


def test_malformed_rows_are_counted_not_fatal(tmp_path: Path) -> None:
    """Rows with the wrong field count are skipped and counted; quoted newlines survive."""
    _write(
        tmp_path / "t.tsv",
        'a\tb\n1\t2\n3\t4\t5\n6\t"multi\nline"\n7\t8\t9\t10\n11\t12\n',
    )
    summary = describe_table(tmp_path / "t.tsv")
    assert summary.rows == 3
    assert summary.bad_rows == 2


def test_read_columns(raw_dir: Path) -> None:
    """The header is read without loading the data."""
    assert read_columns(raw_dir / "pat.tsv") == ["pid", "gdate"]
