"""Test case schema and loading (Stage 1, task item 10). Owner: Kapil.

A test case file stores everything about one test patent except its claim
text, which is read from the collection at run time. The plain-English
rewrite is written from the abstract only.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from patentscout.state import CaseState

Domain = Literal["chemistry", "electronics", "medical", "challenge"]


class TestCase(BaseModel):
    """One test patent treated as a new invention."""

    __test__ = False  # not a pytest class, despite the name

    case_id: str
    domain: Domain
    owner: str
    patent_id: str
    filing_date: date
    title: str
    abstract: str
    plain_english_rewrite: str = ""
    examiner_cited_ids_in_collection: list[str] = Field(default_factory=list)
    examiner_cited_outside_count: int = 0
    notes: str = ""


def load_testcase(path: str | Path) -> TestCase:
    """Read and validate one test case JSON file."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return TestCase.model_validate(raw)


def case_state_from(testcase: TestCase, invention_text: str | None = None) -> CaseState:
    """Build the initial CaseState for a test case.

    The cutoff date is the test patent's filing date, so the answer cannot
    leak in. `invention_text` defaults to the plain-English rewrite; the
    evaluation harness passes the claim text, read from the collection, for
    the claim-text run.
    """
    text = invention_text if invention_text is not None else testcase.plain_english_rewrite
    return CaseState(
        case_id=testcase.case_id,
        invention_text=text,
        cutoff_date=testcase.filing_date,
    )
