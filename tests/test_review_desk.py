"""Review desk tests: the queue, the case view, decisions that resume the graph, new cases.

All offline: the real agents on fake models and the synthetic fixture patents
(conftest fixtures), and an in-memory checkpointer. Tests the logic behind the
Streamlit screen, not the widgets.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from langgraph.checkpoint.memory import MemorySaver

from patentscout.agents import search
from patentscout.config import Config
from patentscout.graph import build_graph
from patentscout.review.desk import ReviewDesk, ReviewError, case_sections, pause_kind
from patentscout.state import CaseState, EarlyStop
from patentscout.testcase import TestCase

pytestmark = pytest.mark.usefixtures(
    "fake_feature_parser",
    "fake_search",
    "fake_comparison",
    "fake_red_team",
    "fake_report_writer",
)

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)


@pytest.fixture()
def desk() -> ReviewDesk:
    """A desk on a fresh in-memory checkpointer."""
    saver = MemorySaver()
    return ReviewDesk(build_graph(saver), saver)


def submit(desk: ReviewDesk, case: TestCase) -> CaseState:
    """Run a fixture case through the desk's new-case path."""
    return desk.submit(case.case_id, case.plain_english_rewrite, case.filing_date)


def test_new_case_runs_end_to_end_and_waits_in_the_queue(desk: ReviewDesk, fixcase1: TestCase) -> None:
    """A submitted invention runs every agent and pauses with a cited draft report."""
    state = submit(desk, fixcase1)

    assert state.status == "awaiting_review"
    assert state.report is not None and state.report.status == "draft"
    assert state.report.statements
    queue = desk.queue()
    assert [(item.case_id, item.kind) for item in queue] == [("FIXCASE1", "final_report")]


def test_approval_is_saved_and_the_case_resumes_to_complete(desk: ReviewDesk, fixcase1: TestCase) -> None:
    """Approve saves a ReviewDecision, resumes the graph and approves the report."""
    submit(desk, fixcase1)
    final = desk.decide("FIXCASE1", " Siddharth ", "approve", now=NOW)

    assert final.status == "complete"
    assert final.report.status == "approved"
    assert final.review.reviewer == "Siddharth"
    assert final.review.decision == "approve"
    assert final.review.timestamp == NOW
    reloaded, paused = desk.load("FIXCASE1")
    assert not paused and reloaded.review == final.review
    assert desk.queue() == []
    assert [s.case_id for s in desk.finished()] == ["FIXCASE1"]


def test_override_is_recorded_with_notes(desk: ReviewDesk, fixcase1: TestCase) -> None:
    """Override marks the report overridden and keeps the reviewer's notes."""
    submit(desk, fixcase1)
    final = desk.decide("FIXCASE1", "Siddharth", "override", "FIX0003 is closer than the report says.", now=NOW)

    assert final.report.status == "overridden"
    assert final.review.decision == "override"
    assert final.review.notes == "FIX0003 is closer than the report says."


def test_override_without_notes_is_refused_and_case_stays_paused(desk: ReviewDesk, fixcase1: TestCase) -> None:
    """The reviewer must say why when overriding; nothing is saved otherwise."""
    submit(desk, fixcase1)

    with pytest.raises(ReviewError, match="notes"):
        desk.decide("FIXCASE1", "Siddharth", "override", "   ")
    state, paused = desk.load("FIXCASE1")
    assert paused and state.review is None


def test_decision_needs_a_reviewer_name(desk: ReviewDesk, fixcase1: TestCase) -> None:
    """A decision without a name is refused."""
    submit(desk, fixcase1)

    with pytest.raises(ReviewError, match="name"):
        desk.decide("FIXCASE1", "", "approve")


def test_deciding_twice_or_an_unknown_case_is_refused(desk: ReviewDesk, fixcase1: TestCase) -> None:
    """A finished case and a missing case cannot be decided."""
    submit(desk, fixcase1)
    desk.decide("FIXCASE1", "Siddharth", "approve")

    with pytest.raises(ReviewError, match="not waiting"):
        desk.decide("FIXCASE1", "Siddharth", "override", "again")
    with pytest.raises(ReviewError, match="No saved case"):
        desk.decide("NOPE", "Siddharth", "approve")


def test_failed_case_shows_up_in_the_queue_with_its_error(
    desk: ReviewDesk, fixcase1: TestCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An agent failure lands in the same queue, first, with the error as the reason."""

    def boom(state: CaseState) -> CaseState:
        raise RuntimeError("search exploded on purpose")

    monkeypatch.setattr(search, "run", boom)
    submit(desk, fixcase1)

    [item] = desk.queue()
    assert item.kind == "needs_review"
    assert "search" in item.reason and "exploded" in item.reason
    final = desk.decide("FIXCASE1", "Siddharth", "approve")
    assert final.status == "complete" and final.report is None


def test_early_stop_shows_up_with_its_reason(desk: ReviewDesk, fixcase2: TestCase) -> None:
    """A vague input stops early and waits at checkpoint 1 with the reason."""
    submit(desk, fixcase2)

    [item] = desk.queue()
    assert item.kind == "early_stop"
    assert "vague" in item.reason.lower()


def test_queue_orders_failures_then_early_stops_then_reports(
    desk: ReviewDesk, fixcase1: TestCase, fixcase2: TestCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reviewer sees the cases that need the most attention first."""
    submit(desk, fixcase1)
    submit(desk, fixcase2)
    monkeypatch.setattr(search, "run", lambda state: (_ for _ in ()).throw(RuntimeError("down")))
    desk.submit("FAILCASE", fixcase1.plain_english_rewrite, fixcase1.filing_date)

    assert [(i.case_id, i.kind) for i in desk.queue()] == [
        ("FAILCASE", "needs_review"),
        ("FIXCASE2", "early_stop"),
        ("FIXCASE1", "final_report"),
    ]


@pytest.mark.parametrize("case_id", ["", " ", "bad id", "a/b", "-start", "x" * 65])
def test_new_case_id_is_checked(desk: ReviewDesk, case_id: str) -> None:
    """Case ids are short and safe."""
    with pytest.raises(ReviewError, match="case id"):
        desk.submit(case_id, "Some invention text.", date(2026, 1, 1))


def test_new_case_needs_text_and_a_fresh_id(desk: ReviewDesk, fixcase1: TestCase) -> None:
    """An empty description and a reused id are refused."""
    with pytest.raises(ReviewError, match="empty"):
        desk.submit("NEW1", "   ", date(2026, 1, 1))
    submit(desk, fixcase1)
    with pytest.raises(ReviewError, match="already exists"):
        submit(desk, fixcase1)


def test_case_view_has_every_section_the_reviewer_needs(desk: ReviewDesk, fixcase1: TestCase) -> None:
    """Invention, features, candidates, comparison, Red Team, report and errors are all shown."""
    state = submit(desk, fixcase1)
    sections = {s.title: s.body for s in case_sections(state, Config().top_k)}

    assert list(sections) == [
        "Invention",
        "Cutoff date",
        "Early stop",
        "Errors",
        "Features",
        "Top candidates",
        "Comparison table",
        "Red Team finding",
        "Draft report",
        "Reviewer decision",
    ]
    assert sections["Invention"] == fixcase1.plain_english_rewrite
    assert "2021-01-01" in sections["Cutoff date"]
    assert "**F1**" in sections["Features"]
    assert "| 1 |" in sections["Top candidates"]
    assert "Quoted claim text" in sections["Comparison table"]
    assert state.red_team.blocker_patent_id in sections["Red Team finding"]
    assert "Novelty report" in sections["Draft report"]
    assert sections["Reviewer decision"] == "_No decision yet._"


def test_case_view_limits_candidates(desk: ReviewDesk, fixcase1: TestCase) -> None:
    """Only the top candidates by rank are listed."""
    state = submit(desk, fixcase1)
    body = {s.title: s.body for s in case_sections(state, 2)}["Top candidates"]

    assert body.count("\n") == 3


def test_pause_kind_prefers_failure_over_early_stop() -> None:
    """A case that failed and stopped early is shown as needing attention."""
    state = CaseState(
        case_id="X",
        invention_text="x",
        cutoff_date=date(2026, 1, 1),
        status="needs_review",
        early_stop=EarlyStop(triggered=True, reason="vague"),
    )

    assert pause_kind(state)[0] == "needs_review"


def test_desk_opens_on_the_run_command_checkpoint_file(tmp_path, fixcase1: TestCase) -> None:
    """The screen and `patentscout.run` share DATA_DIR/checkpoints.db."""
    desk = ReviewDesk.open(Config(data_dir=tmp_path))
    submit(desk, fixcase1)

    assert (tmp_path / "checkpoints.db").exists()
    assert desk.case_ids() == ["FIXCASE1"]
    reopened = ReviewDesk.open(Config(data_dir=tmp_path))
    assert [i.case_id for i in reopened.queue()] == ["FIXCASE1"]


def test_every_saved_state_type_is_registered_for_strict_loading() -> None:
    """Checkpoints hold the state models; all are registered so loading can stay strict."""
    from patentscout.review.desk import SAVED_TYPES

    for name in ("CaseState", "EarlyStop", "Report", "ReviewDecision", "FeatureMatch"):
        assert ("patentscout.state", name) in SAVED_TYPES
