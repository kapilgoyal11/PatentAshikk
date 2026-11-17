"""Verify that a quote really appears in a patent's claim text. Owner: Hamdan.

Pure code, no model (CLAUDE.md section 6.1). A quote counts only when it is
found inside one claim of that patent (section 6.3). Matching follows D12:
exact match after normalizing whitespace, typographic quotes and dashes, and
case-sensitive. The same normalization is applied to the quote and to the
claim text, so a quote copied from a claim always verifies, and a quote with
any changed word, letter case or punctuation does not.
"""

from __future__ import annotations

from typing import NamedTuple, Optional

from patentscout.state import PatentRecord

_TYPOGRAPHIC = str.maketrans(
    {
        "‘": "'",  # left single quotation mark
        "’": "'",  # right single quotation mark
        "‚": "'",  # single low-9 quotation mark
        "‛": "'",  # single high-reversed-9 quotation mark
        "′": "'",  # prime
        "“": '"',  # left double quotation mark
        "”": '"',  # right double quotation mark
        "„": '"',  # double low-9 quotation mark
        "‟": '"',  # double high-reversed-9 quotation mark
        "″": '"',  # double prime
        "‐": "-",  # hyphen
        "‑": "-",  # non-breaking hyphen
        "‒": "-",  # figure dash
        "–": "-",  # en dash
        "—": "-",  # em dash
        "―": "-",  # horizontal bar
        "−": "-",  # minus sign
    }
)


class QuoteCheckResult(NamedTuple):
    """Whether the quote was found, and in which claim."""

    found: bool
    claim_number: Optional[int]


def normalize(text: str) -> str:
    """Apply D12: plain quotes and dashes, single spaces, case unchanged."""
    return " ".join(text.translate(_TYPOGRAPHIC).split())


def check_quote(quote: str, patent: PatentRecord) -> QuoteCheckResult:
    """Return whether `quote` appears in one of the patent's claims, and which."""
    needle = normalize(quote)
    if not needle:
        return QuoteCheckResult(found=False, claim_number=None)
    for claim in patent.claims:
        if needle in normalize(claim.text):
            return QuoteCheckResult(found=True, claim_number=claim.number)
    return QuoteCheckResult(found=False, claim_number=None)
