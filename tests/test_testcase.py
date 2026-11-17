"""Test case schema, loading, and the validation script."""

from __future__ import annotations

import json
from pathlib import Path

from patentscout.testcase import TestCase, case_state_from

import scripts.validate_testcases as validate_testcases


def test_fixture_cases_load(fixcase1: TestCase, fixcase2: TestCase) -> None:
    """Both fixture case files validate against the schema."""
    assert fixcase1.case_id == "FIXCASE1"
    assert fixcase1.examiner_cited_ids_in_collection == [
        "FIX0001",
        "FIX0003",
        "FIX0007",
    ]
    assert fixcase2.domain == "chemistry"


def test_case_state_uses_filing_date_as_cutoff(fixcase1: TestCase) -> None:
    """The cutoff is the test patent's filing date, so the answer cannot leak."""
    state = case_state_from(fixcase1)
    assert state.cutoff_date == fixcase1.filing_date
    assert state.invention_text == fixcase1.plain_english_rewrite


def test_case_state_accepts_claim_text_override(fixcase1: TestCase) -> None:
    """The claim-text run passes the claim text read from the collection."""
    state = case_state_from(fixcase1, invention_text="claim text from collection")
    assert state.invention_text == "claim text from collection"


def test_validate_dir_reports_problems(tmp_path: Path, fixcase1: TestCase) -> None:
    """The validator catches bad schema, duplicate ids and empty rewrites."""
    good = fixcase1.model_dump(mode="json")
    (tmp_path / "a.json").write_text(json.dumps(good), encoding="utf-8")
    duplicate = dict(good)
    (tmp_path / "b.json").write_text(json.dumps(duplicate), encoding="utf-8")
    empty = dict(good, case_id="EMPTY1", plain_english_rewrite="")
    (tmp_path / "c.json").write_text(json.dumps(empty), encoding="utf-8")
    (tmp_path / "d.json").write_text('{"case_id": "broken"}', encoding="utf-8")
    count, problems = validate_testcases.validate_dir(tmp_path)
    assert count == 4
    text = "\n".join(problems)
    assert "duplicate case_id" in text
    assert "still empty" in text
    assert "d.json" in text


def test_validate_dir_passes_fixture_cases() -> None:
    """The committed fixture cases validate cleanly."""
    cases_dir = Path(__file__).resolve().parent / "fixtures" / "cases"
    count, problems = validate_testcases.validate_dir(cases_dir)
    assert count == 2
    assert problems == []
