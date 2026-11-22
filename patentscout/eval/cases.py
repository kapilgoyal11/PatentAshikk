"""Test cases for the evaluation and the two phrasings of each. Owner: Kapil.

Proposal section 5.2: each case runs twice, once with the patent's own claim
text and once with the plain-English rewrite. Claim text is read from the
collection at run time, never stored in the case file. Challenge cases
(testcases/challenge/) are Karan's separate safety tests, not part of the 30.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Mapping, Optional, Sequence

from patentscout.state import CaseState, PatentRecord
from patentscout.testcase import TestCase, case_state_from, load_testcase

Phrasing = Literal["claims", "rewrite"]
PHRASINGS: tuple[Phrasing, ...] = ("claims", "rewrite")
EVAL_DOMAINS = ("chemistry", "electronics", "medical")
TESTCASES_DIR = Path(__file__).resolve().parents[2] / "testcases"


def load_eval_cases(paths: Optional[Sequence[str | Path]] = None) -> list[TestCase]:
    """Load the given case files, or every evaluation case; challenge cases are left out."""
    if paths:
        files = [Path(p) for p in paths]
    else:
        files = sorted(f for domain in EVAL_DOMAINS for f in (TESTCASES_DIR / domain).glob("*.json"))
    cases = [load_testcase(f) for f in files]
    return sorted(
        (c for c in cases if c.domain in EVAL_DOMAINS),
        key=lambda c: (EVAL_DOMAINS.index(c.domain), c.case_id),
    )


def claim_text(patent: PatentRecord) -> str:
    """All of a patent's claims, numbered and in order."""
    return "\n".join(f"{c.number}. {c.text}" for c in sorted(patent.claims, key=lambda c: c.number))


def invention_text(
    case: TestCase, phrasing: Phrasing, test_patents: Mapping[str, PatentRecord]
) -> Optional[str]:
    """The input for one phrasing; None when the claims are needed but the patent is missing."""
    if phrasing == "rewrite":
        return case.plain_english_rewrite
    patent = test_patents.get(case.patent_id)
    return claim_text(patent) if patent is not None else None


def initial_state(case: TestCase, phrasing: Phrasing, text: str) -> CaseState:
    """The starting CaseState for one run; the cutoff is the test patent's filing date."""
    state = case_state_from(case, invention_text=text)
    return state.model_copy(update={"case_id": f"{case.case_id}__{phrasing}"})
