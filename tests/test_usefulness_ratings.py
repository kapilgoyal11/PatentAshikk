"""Checks on results/usefulness_ratings.csv, so a mistyped row is caught in the pull request."""

from __future__ import annotations

import csv
from pathlib import Path

from patentscout.eval.cases import load_eval_cases
from patentscout.eval.sheets import read_ratings

RATINGS_FILE = Path(__file__).resolve().parents[1] / "results" / "usefulness_ratings.csv"
COLUMNS = ["case_id", "rater", "rater_type", "rating", "comments"]
RATER_TYPES = {"team member", "classmate", "professional"}


def rows() -> list[dict[str, str]]:
    """Every row of the ratings file."""
    with open(RATINGS_FILE, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_file_has_the_columns_the_evaluation_reads() -> None:
    """The header is exactly the agreed columns, in order."""
    with open(RATINGS_FILE, newline="", encoding="utf-8") as handle:
        assert next(csv.reader(handle)) == COLUMNS


def test_every_rating_is_read_without_problems() -> None:
    """The evaluation's reader accepts every row (rating is a whole number from 1 to 5)."""
    ratings = read_ratings(RATINGS_FILE)

    assert ratings is not None
    assert ratings.problems == []
    assert ratings.count == len(rows())


def test_every_row_names_a_known_case_a_rater_and_a_rater_type() -> None:
    """Case ids exist, the rater is named, and the rater type is one of the three."""
    case_ids = {c.case_id for c in load_eval_cases()}
    for line, row in enumerate(rows(), start=2):
        assert row["case_id"].strip() in case_ids, f"line {line}: unknown case {row['case_id']!r}"
        assert row["rater"].strip(), f"line {line}: rater is empty"
        assert row["rater_type"].strip() in RATER_TYPES, f"line {line}: rater_type {row['rater_type']!r}"


def test_one_rating_per_report_per_rater() -> None:
    """Nobody rates the same report twice."""
    keys = [(r["case_id"].strip(), r["rater"].strip().lower()) for r in rows()]
    assert len(keys) == len(set(keys))


def test_header_only_file_counts_as_no_ratings_yet(tmp_path: Path) -> None:
    """Before anyone rates, the summary shows n/a instead of a mean."""
    path = tmp_path / "usefulness_ratings.csv"
    path.write_text(",".join(COLUMNS) + "\n", encoding="utf-8")
    ratings = read_ratings(path)

    assert ratings is not None and ratings.mean is None and ratings.count == 0
