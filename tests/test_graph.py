"""Graph tests: stub run end to end, early stop, failure path, saved-case reuse."""

from __future__ import annotations

from datetime import datetime, timezone
from types import ModuleType

import pytest
from langgraph.checkpoint.memory import MemorySaver

from patentscout.agents import (
    comparison,
    feature_parser,
    red_team,
    report_writer,
    search,
)
from patentscout.graph import build_graph
from patentscout.state import CaseState, ReviewDecision
from patentscout.testcase import TestCase, case_state_from

pytestmark = pytest.mark.usefixtures(
    "fake_feature_parser",
    "fake_search",
    "fake_comparison",
    "fake_red_team",
    "fake_report_writer",
)

AGENTS: dict[str, ModuleType] = {
    "feature_parser": feature_parser,
    "search": search,
    "comparison": comparison,
    "red_team": red_team,
    "report_writer": report_writer,
}


@pytest.fixture()
def calls(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Count how often each agent runs, without changing its behavior."""
    counters = {name: 0 for name in AGENTS}

    def wrap(name: str, module: ModuleType) -> None:
        original = module.run

        def wrapped(state: CaseState) -> CaseState:
            counters[name] += 1
            return original(state)

        monkeypatch.setattr(module, "run", wrapped)

    for name, module in AGENTS.items():
        wrap(name, module)
    return counters


def _thread(case_id: str) -> dict:
    """The LangGraph config for one case's thread."""
    return {"configurable": {"thread_id": case_id}}


def _decision() -> dict:
    """A canned approval decision as checkpoint-safe plain data."""
    return ReviewDecision(
        reviewer="tester",
        decision="approve",
        notes="",
        timestamp=datetime.now(timezone.utc),
    ).model_dump(mode="json")


def test_end_to_end_stub_run_pauses_for_review(
    fixcase1: TestCase, calls: dict[str, int]
) -> None:
    """All five stubs run, the case pauses at review, and approval completes it."""
    graph = build_graph(MemorySaver())
    thread = _thread(fixcase1.case_id)
    values = graph.invoke(case_state_from(fixcase1), thread)
    state = CaseState.model_validate(values)

    assert all(count == 1 for count in calls.values())
    assert state.status == "awaiting_review"
    assert graph.get_state(thread).next == ("review",)
    assert 0 < len(state.candidates) <= 20
    assert {"FIX0011", "FIX0012"}.isdisjoint(c.patent_id for c in state.candidates)
    assert len(state.search_attempts) >= 1
    assert state.report is not None and state.report.status == "draft"
    assert state.report.statements, "stub report should cite verified matches"
    assert all(
        citation.quote
        for statement in state.report.statements
        for citation in statement.citations
    )

    graph.update_state(thread, {"review": _decision()}, as_node="gate")
    final = CaseState.model_validate(graph.invoke(None, thread))
    assert final.status == "complete"
    assert final.report is not None and final.report.status == "approved"


def test_vague_input_takes_early_stop_route(
    fixcase2: TestCase, calls: dict[str, int]
) -> None:
    """A vague case skips the later agents and goes straight to the reviewer."""
    graph = build_graph(MemorySaver())
    thread = _thread(fixcase2.case_id)
    state = CaseState.model_validate(graph.invoke(case_state_from(fixcase2), thread))

    assert state.early_stop.triggered
    assert "vague" in state.early_stop.reason.lower()
    assert state.status == "awaiting_review"
    assert graph.get_state(thread).next == ("review",)
    assert calls["feature_parser"] == 1
    assert calls["search"] == 0
    assert calls["report_writer"] == 0
    assert state.candidates == []


def test_agent_failure_lands_in_needs_review_without_crash(
    fixcase1: TestCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An agent exception is recorded and the case waits for the reviewer."""

    def boom(state: CaseState) -> CaseState:
        raise RuntimeError("search exploded on purpose")

    monkeypatch.setattr(search, "run", boom)
    graph = build_graph(MemorySaver())
    thread = _thread(fixcase1.case_id)
    state = CaseState.model_validate(graph.invoke(case_state_from(fixcase1), thread))

    assert state.status == "needs_review"
    assert len(state.errors) == 1
    assert state.errors[0].agent == "search"
    assert "exploded" in state.errors[0].message
    assert graph.get_state(thread).next == ("review",)

    graph.update_state(thread, {"review": _decision()}, as_node="gate")
    final = CaseState.model_validate(graph.invoke(None, thread))
    assert final.status == "complete"


def test_saved_case_is_reused_not_recomputed(
    fixcase1: TestCase, calls: dict[str, int]
) -> None:
    """Re-running a saved case reuses the checkpoint; no agent runs again."""
    graph = build_graph(MemorySaver())
    thread = _thread(fixcase1.case_id)
    graph.invoke(case_state_from(fixcase1), thread)
    assert sum(calls.values()) == 5

    snapshot = graph.get_state(thread)
    assert snapshot.values, "checkpoint should hold the saved case"
    assert snapshot.next == ("review",)

    reloaded = CaseState.model_validate(snapshot.values)
    assert reloaded.case_id == fixcase1.case_id
    assert reloaded.candidates == CaseState.model_validate(snapshot.values).candidates
    assert len(reloaded.candidates) > 0
    assert sum(calls.values()) == 5, "reusing the checkpoint must not re-run agents"
