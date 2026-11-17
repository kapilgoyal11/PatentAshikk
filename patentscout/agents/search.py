"""Search agent. Owner: Kapil (real build: Stage 2).

STUB with the final signature. Returns canned fixture candidates. Stage 2
runs one query per feature through `tools.retrieval`, self-checks feature
coverage, and rewrites weak queries at most twice (D10), recording every
pass as a SearchAttempt.
"""

from __future__ import annotations

from patentscout.state import Candidate, CaseState, SearchAttempt

_CANNED = [
    ("FIX0001", 0.92),
    ("FIX0003", 0.81),
    ("FIX0007", 0.74),
]


def run(state: CaseState) -> CaseState:
    """Fill `candidates` and `search_attempts` with canned fixture output."""
    candidates = [
        Candidate(
            patent_id=pid,
            rank=i + 1,
            score=score,
            matched_feature_ids=[f.feature_id for f in state.features[:1]],
            method="combined",
        )
        for i, (pid, score) in enumerate(_CANNED)
    ]
    attempt = SearchAttempt(
        attempt=1,
        queries=[" ".join(f.search_terms) for f in state.features],
        features_uncovered=[],
    )
    return state.model_copy(
        update={"candidates": candidates, "search_attempts": [attempt]}
    )
