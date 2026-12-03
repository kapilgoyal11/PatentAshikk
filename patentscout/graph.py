"""The LangGraph pipeline (CLAUDE.md section 4). Owner: Kapil.

Pipeline: feature_parser -> search -> comparison -> red_team -> report_writer
-> gate -> review -> END. Both human checkpoints are the single interrupt
before `review`: the early-stop routes (checkpoint 1) and the normal flow
(checkpoint 2) all pause there for the human decision.

Early stop (D11): each agent sets `early_stop` when its own condition fires
(Feature Parser: vague input; Search: an uncovered feature after retries;
Comparison: too many failed quotes; Red Team: one patent covers everything).
Routing only reads the state. As a safety net, routing also treats a Red Team
finding with `covers_all_features` as review-bound.

Failure: every agent runs inside a guard. An exception is recorded in
`errors`, the case gets status `needs_review`, and it goes to the reviewer.
Nothing crashes. A checkpointer saves every case, so a re-run resumes
instead of recomputing.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import ModuleType
from typing import Any, Callable

from langgraph.graph import END, START, StateGraph

from patentscout.agents import (
    comparison,
    feature_parser,
    red_team,
    report_writer,
    search,
)
from patentscout.state import CaseError, CaseState

logger = logging.getLogger(__name__)


def _guarded(name: str, module: ModuleType) -> Callable[[CaseState], dict[str, Any]]:
    """Wrap an agent module's run() so a failure routes to review, not a crash."""

    def node(state: CaseState) -> dict[str, Any]:
        """Run one agent; on failure record the error and mark needs_review."""
        try:
            return module.run(state).model_dump()
        except Exception as error:  # recorded per CLAUDE.md section 4; never bare
            logger.warning("Agent %s failed on case %s: %s", name, state.case_id, error)
            failure = CaseError(
                agent=name,
                message=f"{type(error).__name__}: {error}",
                timestamp=datetime.now(timezone.utc),
            )
            return {"errors": state.errors + [failure], "status": "needs_review"}

    return node


def _route_after(
    next_node: str, extra: Callable[[CaseState], bool] | None = None
) -> Callable[[CaseState], str]:
    """Route to the gate on failure or early stop, else to the next agent."""

    def route(state: CaseState) -> str:
        """Pick the next node from the case state."""
        if state.status == "needs_review" or state.early_stop.triggered:
            return "gate"
        if extra is not None and extra(state):
            return "gate"
        return next_node

    return route


def _red_team_covers_all(state: CaseState) -> bool:
    """Return whether the Red Team found a patent covering every feature (D11a)."""
    return state.red_team is not None and state.red_team.covers_all_features


def _gate(state: CaseState) -> dict[str, Any]:
    """Mark the case as awaiting the human reviewer, unless it needs review."""
    if state.status == "needs_review":
        return {}
    return {"status": "awaiting_review"}


def _review(state: CaseState) -> dict[str, Any]:
    """Apply the human decision set via update_state; both checkpoints end here."""
    if state.review is None:
        logger.warning("Review node ran without a decision on case %s", state.case_id)
        return {}
    updates: dict[str, Any] = {"status": "complete"}
    if state.report is not None:
        report = state.report.model_copy(
            update={
                "status": "approved"
                if state.review.decision == "approve"
                else "overridden"
            }
        )
        updates["report"] = report.model_dump()
    return updates


def build_graph(checkpointer: Any = None):
    """Compile the PatentAshikk graph with the interrupt before review."""
    builder = StateGraph(CaseState)
    builder.add_node("feature_parser", _guarded("feature_parser", feature_parser))
    builder.add_node("search", _guarded("search", search))
    builder.add_node("comparison", _guarded("comparison", comparison))
    builder.add_node("red_team", _guarded("red_team", red_team))
    builder.add_node("report_writer", _guarded("report_writer", report_writer))
    builder.add_node("gate", _gate)
    builder.add_node("review", _review)

    builder.add_edge(START, "feature_parser")
    builder.add_conditional_edges(
        "feature_parser", _route_after("search"), ["search", "gate"]
    )
    builder.add_conditional_edges(
        "search", _route_after("comparison"), ["comparison", "gate"]
    )
    builder.add_conditional_edges(
        "comparison", _route_after("red_team"), ["red_team", "gate"]
    )
    builder.add_conditional_edges(
        "red_team",
        _route_after("report_writer", extra=_red_team_covers_all),
        ["report_writer", "gate"],
    )
    builder.add_edge("report_writer", "gate")
    builder.add_edge("gate", "review")
    builder.add_edge("review", END)

    return builder.compile(checkpointer=checkpointer, interrupt_before=["review"])
