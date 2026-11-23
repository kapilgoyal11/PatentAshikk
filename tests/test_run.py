"""The run command: fresh run, reuse of the saved case, review decision."""

from __future__ import annotations

from pathlib import Path

import pytest

from patentscout import run as run_module
from patentscout.graph import build_graph
from patentscout.run import _checkpointer
from patentscout.state import CaseState

pytestmark = pytest.mark.usefixtures(
    "fake_feature_parser",
    "fake_search",
    "fake_comparison",
    "fake_red_team",
    "fake_report_writer",
)

CASE1 = str(
    Path(__file__).resolve().parent / "fixtures" / "cases" / "FIXCASE1.json"
)


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point DATA_DIR at a temporary directory for checkpoints."""
    target = tmp_path / "data"
    monkeypatch.setenv("DATA_DIR", str(target))
    return target


def _saved_state(data_dir: Path, case_id: str) -> CaseState:
    """Read the saved case back from the run command's checkpointer."""
    graph = build_graph(_checkpointer(data_dir))
    values = graph.get_state({"configurable": {"thread_id": case_id}}).values
    return CaseState.model_validate(values)


def test_run_then_reuse_then_review(data_dir: Path) -> None:
    """A case runs, pauses, is reused on re-run, and finishes on --review."""
    assert run_module.main([CASE1]) == 0
    first = _saved_state(data_dir, "FIXCASE1")
    assert first.status == "awaiting_review"

    assert run_module.main([CASE1]) == 0
    assert _saved_state(data_dir, "FIXCASE1") == first

    assert (
        run_module.main([CASE1, "--review", "approve", "--reviewer", "tester"]) == 0
    )
    final = _saved_state(data_dir, "FIXCASE1")
    assert final.status == "complete"
    assert final.review is not None and final.review.reviewer == "tester"


def test_review_without_saved_case_fails_cleanly(data_dir: Path) -> None:
    """Asking to review a case that never ran is an error, not a crash."""
    assert run_module.main([CASE1, "--review", "approve"]) == 1
