"""Hand-check sheets, label read-back, ratings file and the rewrite overlap check."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

import pytest

from patentscout.eval.overlap import check_rewrites
from patentscout.eval.runner import RunRecord
from patentscout.eval.sheets import (
    FEATURE_SHEET,
    MISSES_SHEET,
    export_feature_sheets,
    export_miss_sheets,
    read_labels,
    read_ratings,
)
from patentscout.state import Candidate, CaseState, Feature, FeatureMatch, PatentRecord
from patentscout.testcase import TestCase


def _case(case_id: str, domain: str, owner: str, cited: list[str]) -> TestCase:
    """A case with the given owner and answer key."""
    return TestCase(
        case_id=case_id, domain=domain, owner=owner, patent_id="FIX0010", filing_date=date(2021, 1, 1),
        title=f"title {case_id}", abstract=f"abstract {case_id}", plain_english_rewrite="r",
        examiner_cited_ids_in_collection=cited,
    )


CASES = {
    "A": _case("A", "chemistry", "Ishaan", ["FIX0001"]),
    "B": _case("B", "chemistry", "Karan", ["FIX0002"]),
    "C": _case("C", "medical", "Hamdan", ["FIX0004"]),
}


def _record(case_id: str, phrasing: str, ranked: list[str], system: str = "patentscout") -> RunRecord:
    """A finished run whose candidates are `ranked` and with one match per candidate."""
    state = CaseState(
        case_id=f"{case_id}__{phrasing}", invention_text="x", cutoff_date=date(2021, 1, 1),
        features=[Feature(feature_id="F1", text="feature one")],
        candidates=[Candidate(patent_id=p, rank=i, score=1.0, method="combined") for i, p in enumerate(ranked, 1)],
        matches=[FeatureMatch(feature_id="F1", patent_id=p, verdict="covered", quote="q", claim_number=1) for p in ranked],
    )
    return RunRecord(case_id, phrasing, system, "done", state=state)


def _getter(collection_by_id: dict[str, PatentRecord]):
    """Look up fixture patents."""
    return lambda ids: {i: collection_by_id[i] for i in ids if i in collection_by_id}


RECORDS = [
    _record("A", "rewrite", ["FIX0001", "FIX0003", "FIX0005", "FIX0010"]),
    _record("A", "claims", ["FIX0003", "FIX0006"]),
    _record("B", "rewrite", ["FIX0002", "FIX0007"]),
    _record("C", "rewrite", ["FIX0004", "FIX0009"]),
    _record("C", "rewrite", ["FIX0008"], system="keyword"),
]


def _rows(path: Path) -> list[dict]:
    """Read a sheet."""
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_feature_sheets_sample_per_domain_one_file_per_owner(tmp_path: Path, collection_by_id: dict) -> None:
    """Chemistry has 8 matches, medical 2: sample 3 per domain, split by case owner, PatentAshikk only."""
    written = export_feature_sheets(RECORDS, CASES, _getter(collection_by_id), 3, 7, tmp_path)
    names = {p.name for p in written}
    assert "feature_match_Hamdan.csv" in names
    assert names <= {"feature_match_Hamdan.csv", "feature_match_Ishaan.csv", "feature_match_Karan.csv"}
    for path in written:
        owner = path.stem.removeprefix("feature_match_")
        assert all(CASES[r["case_id"]].owner == owner for r in _rows(path)), "each owner gets only their own cases"
    rows = [row for p in written for row in _rows(p)]
    assert sum(1 for r in rows if r["case_id"] in "AB") == 3
    assert sum(1 for r in rows if r["case_id"] == "C") == 2
    assert all(r["label"] == "" for r in rows)
    assert all(r["claim_text"] for r in rows if r["patent_id"] in collection_by_id)
    assert "FIX0008" not in {r["patent_id"] for r in rows}, "keyword runs have no matches to label"


def test_feature_sample_is_repeatable(tmp_path: Path, collection_by_id: dict) -> None:
    """The same seed gives the same sample."""
    first = export_feature_sheets(RECORDS, CASES, _getter(collection_by_id), 3, 7, tmp_path / "a")
    second = export_feature_sheets(RECORDS, CASES, _getter(collection_by_id), 3, 7, tmp_path / "b")
    assert [_rows(p) for p in first] == [_rows(p) for p in second]


def test_existing_sheet_is_never_overwritten(tmp_path: Path, collection_by_id: dict) -> None:
    """A sheet that may already hold labels is left alone."""
    export_miss_sheets(RECORDS, CASES, _getter(collection_by_id), 5, 20, 7, tmp_path)
    sheet = tmp_path / "valid_misses_Hamdan.csv"
    sheet.write_text("labelled already", encoding="utf-8")
    export_miss_sheets(RECORDS, CASES, _getter(collection_by_id), 5, 20, 7, tmp_path)
    assert sheet.read_text(encoding="utf-8") == "labelled already"


def test_miss_sheets_exclude_cited_and_the_test_patent(tmp_path: Path, collection_by_id: dict) -> None:
    """Only found-but-not-cited patents, at most per_case per case, from both phrasings."""
    written = export_miss_sheets(RECORDS, CASES, _getter(collection_by_id), 2, 20, 7, tmp_path)
    rows = {r["item_id"] for p in written for r in _rows(p)}
    a_rows = [i for i in rows if i.startswith("A|")]
    assert len(a_rows) == 2
    assert not any(i.endswith(("FIX0001", "FIX0010")) for i in a_rows), "cited and test patent excluded"
    assert {i for i in rows if i.startswith("B|")} == {"B|FIX0007"}


def _write_sheet(path: Path, column: str, values: list[str]) -> None:
    """A returned sheet with the given labels."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["item_id", column])
        writer.writeheader()
        writer.writerows({"item_id": str(i), column: v} for i, v in enumerate(values))


def test_read_labels_counts_and_flags_unknown_values(tmp_path: Path) -> None:
    """correct/incorrect counted, blanks skipped, unknown values reported."""
    _write_sheet(tmp_path / f"{FEATURE_SHEET}_Ishaan.csv", "label", ["correct", "Incorrect", "", "maybe"])
    _write_sheet(tmp_path / f"{FEATURE_SHEET}_Karan.csv", "label", ["C", "correct"])
    tally = read_labels(tmp_path, FEATURE_SHEET)
    assert (tally.positive, tally.negative, tally.unlabelled) == (3, 1, 1)
    assert tally.share == pytest.approx(0.75)
    assert len(tally.problems) == 1 and "maybe" in tally.problems[0]


def test_read_labels_without_sheets_is_na(tmp_path: Path) -> None:
    """No labels yet: the measure is n/a."""
    assert read_labels(tmp_path, MISSES_SHEET).share is None


def test_read_ratings(tmp_path: Path) -> None:
    """Mean rating overall and per rater type; bad rows reported; missing file is n/a."""
    assert read_ratings(tmp_path / "missing.csv") is None
    path = tmp_path / "usefulness_ratings.csv"
    path.write_text(
        "case_id,rater,rater_type,rating,comments\n"
        "A,r1,classmate,4,ok\nA,r2,classmate,5,\nB,p1,professional,3,\nB,r3,classmate,9,typo\n",
        encoding="utf-8",
    )
    ratings = read_ratings(path)
    assert ratings.count == 3 and ratings.mean == pytest.approx(4.0)
    assert ratings.by_rater_type == {"classmate": (2, 4.5), "professional": (1, 3.0)}
    assert len(ratings.problems) == 1


def test_overlap_check_flags_copied_rewrites(collection_by_id: dict) -> None:
    """A rewrite copying claim terms is flagged; a missing test patent is noted, not guessed."""
    copied = _case("X", "electronics", "Albarrak", []).model_copy(update={
        "plain_english_rewrite": "A fake preheater configured to warm a battery cell to a target temperature before fast charging."})
    honest = copied.model_copy(update={"case_id": "Y", "plain_english_rewrite": "We heat the pack first so quick top-ups do less damage."})
    missing = copied.model_copy(update={"case_id": "Z", "patent_id": "NOPE"})
    results = {r.case_id: r for r in check_rewrites([copied, honest, missing], collection_by_id, 0.4)}
    assert results["X"].flagged and results["X"].overlap > 0.4
    assert not results["Y"].flagged
    assert results["Z"].overlap is None and "not in the collection" in results["Z"].note
