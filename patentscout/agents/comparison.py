"""Comparison agent. Owner: Hamdan.

STUB with the final signature. Emits a canned feature-by-patent table whose
quotes are verbatim from the fixture claims, so the quote checker verifies
them. The real version asks the model per feature-patent pair, verifies every
quote with `tools.quote_checker`, and re-asks once for unsupported quotes
(D10); it sets the early stop when more than half of quotes fail (D11b).
"""

from __future__ import annotations

from patentscout.state import CaseState, FeatureMatch

_CANNED_QUOTES = {
    "FIX0001": ("a thermal cutoff circuit connected to a cell stack", 1),
    "FIX0003": ("compute state of charge from measured cell voltage and current", 1),
    "FIX0007": ("equalize charge among series-connected cells during charging", 1),
}


def run(state: CaseState) -> CaseState:
    """Fill `matches` with one canned verified match per candidate."""
    matches = []
    for feature, candidate in zip(state.features, state.candidates):
        quote, claim_number = _CANNED_QUOTES.get(candidate.patent_id, (None, None))
        matches.append(
            FeatureMatch(
                feature_id=feature.feature_id,
                patent_id=candidate.patent_id,
                verdict="covered" if quote else "not_verified",
                quote=quote,
                claim_number=claim_number,
                quote_verified=quote is not None,
            )
        )
    return state.model_copy(update={"matches": matches})
