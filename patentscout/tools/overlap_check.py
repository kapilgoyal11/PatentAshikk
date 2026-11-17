"""Word-overlap check for plain-English rewrites. Owner: Kapil.

Flags a rewrite that copies too many distinctive terms from the patent's
claims (proposal section 5.2). The threshold lives in config.
"""

from __future__ import annotations

import re

_STOPWORDS = frozenset(
    """a an and are as at be by for from has have in into is it of on or said
    such that the their then there these this to when where wherein which with
    comprising comprises configured method system device apparatus claim
    claims""".split()
)

_TOKEN = re.compile(r"[a-z]+")


def distinctive_terms(text: str) -> set[str]:
    """Return the lowercased content words of `text` (4+ letters, no stopwords)."""
    return {
        t for t in _TOKEN.findall(text.lower()) if len(t) >= 4 and t not in _STOPWORDS
    }


def overlap_fraction(rewrite: str, claims_text: str) -> float:
    """Return the share of the rewrite's distinctive terms found in the claims."""
    rewrite_terms = distinctive_terms(rewrite)
    if not rewrite_terms:
        return 0.0
    claim_terms = distinctive_terms(claims_text)
    return len(rewrite_terms & claim_terms) / len(rewrite_terms)


def is_flagged(rewrite: str, claims_text: str, threshold: float) -> bool:
    """Return whether the rewrite copies too many claim terms (above threshold)."""
    return overlap_fraction(rewrite, claims_text) > threshold
