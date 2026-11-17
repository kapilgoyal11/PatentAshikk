"""Report Writer agent. Owner: Siddharth.

STUB with the final signature. Builds a draft report from verified matches,
one citation per statement, with the fixed limitations text. The real version
drafts with the model and runs every statement through
`tools.citation_checker`.
"""

from __future__ import annotations

from patentscout.state import (
    LIMITATIONS_TEXT,
    CaseState,
    Citation,
    Report,
    ReportStatement,
)


def run(state: CaseState) -> CaseState:
    """Fill `report` with a canned draft citing the verified matches."""
    statements = [
        ReportStatement(
            text=(
                f"Feature {m.feature_id} appears close to patent "
                f"{m.patent_id}, which claims the quoted text."
            ),
            citations=[
                Citation(
                    patent_id=m.patent_id,
                    claim_number=m.claim_number,
                    quote=m.quote or "",
                )
            ],
        )
        for m in state.matches
        if m.quote_verified and m.quote
    ]
    report = Report(statements=statements, limitations=LIMITATIONS_TEXT, status="draft")
    return state.model_copy(update={"report": report})
