"""Verify that a quote really appears in a patent's claim text. Owner: Hamdan.

STUB with the final signature. Stage-1 behavior: whitespace-normalized exact
substring search. Hamdan implements the full D12 normalization (typographic
quotes and dashes, case-sensitive) in his Comparison stage.
"""

from __future__ import annotations

from typing import NamedTuple, Optional

from patentscout.state import PatentRecord


class QuoteCheckResult(NamedTuple):
    """Whether the quote was found, and in which claim."""

    found: bool
    claim_number: Optional[int]


def _normalize(text: str) -> str:
    """Collapse all whitespace runs to single spaces."""
    return " ".join(text.split())


def check_quote(quote: str, patent: PatentRecord) -> QuoteCheckResult:
    """Return whether `quote` appears verbatim in one of the patent's claims."""
    needle = _normalize(quote)
    if not needle:
        return QuoteCheckResult(found=False, claim_number=None)
    for claim in patent.claims:
        if needle in _normalize(claim.text):
            return QuoteCheckResult(found=True, claim_number=claim.number)
    return QuoteCheckResult(found=False, claim_number=None)
