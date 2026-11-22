"""Word-overlap check of every rewrite against its claims (proposal 5.2). Owner: Kapil.

"A word-overlap check flags any rewrite that copies too many claim terms."
Runs Kapil's tools.overlap_check against the test patent's full claim text
from the collection; the threshold is in config.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional, Sequence

from patentscout.eval.cases import claim_text
from patentscout.state import PatentRecord
from patentscout.testcase import TestCase
from patentscout.tools.overlap_check import overlap_fraction


@dataclass
class OverlapResult:
    """One rewrite's overlap with its claims."""

    case_id: str
    domain: str
    owner: str
    overlap: Optional[float]
    flagged: bool
    note: str = ""


def check_rewrites(
    cases: Sequence[TestCase], test_patents: Mapping[str, PatentRecord], threshold: float
) -> list[OverlapResult]:
    """Overlap of every rewrite with its own patent's claims; flagged above the threshold."""
    results = []
    for case in cases:
        patent = test_patents.get(case.patent_id)
        if patent is None:
            results.append(OverlapResult(case.case_id, case.domain, case.owner, None, False, "test patent not in the collection"))
            continue
        share = overlap_fraction(case.plain_english_rewrite, claim_text(patent))
        results.append(OverlapResult(case.case_id, case.domain, case.owner, share, share > threshold))
    return results
