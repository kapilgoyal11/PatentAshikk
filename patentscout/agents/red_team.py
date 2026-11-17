"""Red Team agent. Owner: Karan.

STUB with the final signature. Picks the first covered match as the likeliest
blocker. The real version reasons over the comparison table with the model,
may request one extra targeted search (D10), and sets the early stop when one
patent has a verified quote for every feature (D11a).
"""

from __future__ import annotations

from patentscout.state import CaseState, RedTeamFinding


def run(state: CaseState) -> CaseState:
    """Fill `red_team` with a canned finding based on the matches."""
    covered = [m for m in state.matches if m.verdict == "covered"]
    blocker = covered[0].patent_id if covered else None
    finding = RedTeamFinding(
        blocker_patent_id=blocker,
        reasoning=(
            "Stub finding: picked the first covered match as the likeliest "
            "blocker. Real reasoning arrives with Karan's stage."
        ),
        covers_all_features=False,
        extra_search_used=False,
    )
    return state.model_copy(update={"red_team": finding})
