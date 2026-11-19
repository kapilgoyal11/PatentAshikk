"""scripts/cost_test.py: aggregation, report, prerequisites, model switching."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import scripts.cost_test as cost_test
from patentscout.config import Config
from patentscout.state import CaseError, CaseState, UsageRecord
from patentscout.testcase import TestCase

PRICES = {
    "model-a": {"input": 1.0, "output": 5.0},
    "model-b": {"input": 3.0, "output": 15.0},
}


def _usage(agent: str, model: str, cost: float) -> UsageRecord:
    """One usage record with round numbers."""
    return UsageRecord(
        agent=agent, model=model, input_tokens=100, output_tokens=10, cost=cost, seconds=2.0
    )


def _runner(testcase: TestCase, model: str) -> tuple[CaseState, float]:
    """A fake pipeline: model-a costs 0.01 per call, model-b 0.03; 2 calls per case."""
    per_call = 0.01 if model == "model-a" else 0.03
    state = CaseState(
        case_id=testcase.case_id,
        invention_text="t",
        cutoff_date=testcase.filing_date,
        usage=[_usage("feature_parser", model, per_call), _usage("search", model, per_call)],
        status="awaiting_review",
    )
    if testcase.case_id == "FIXCASE2":
        state = state.model_copy(
            update={
                "errors": [
                    CaseError(agent="search", message="x", timestamp=datetime.now(timezone.utc))
                ]
            }
        )
    return state, 5.0


def test_cost_rows_and_saved_outputs(
    tmp_path: Path, fixcase1: TestCase, fixcase2: TestCase
) -> None:
    """One row per model and case, summed from UsageRecords, outputs saved."""
    rows = cost_test.run_cost_test(
        [fixcase1, fixcase2], ["model-a", "model-b"], run_case=_runner, save_dir=tmp_path
    )
    assert [(r.model, r.case_id) for r in rows] == [
        ("model-a", "FIXCASE1"),
        ("model-a", "FIXCASE2"),
        ("model-b", "FIXCASE1"),
        ("model-b", "FIXCASE2"),
    ]
    first = rows[0]
    assert (first.calls, first.input_tokens, first.output_tokens) == (2, 200, 20)
    assert first.cost == pytest.approx(0.02)
    assert first.model_seconds == pytest.approx(4.0)
    assert first.agents == ["feature_parser", "search"]
    assert rows[1].errors == 1
    saved = json.loads((tmp_path / "model-b" / "FIXCASE1.json").read_text())
    assert saved["case_id"] == "FIXCASE1"


def test_report_totals_and_projection(fixcase1: TestCase, fixcase2: TestCase) -> None:
    """The report has per-model totals, a 60-run projection, per-case rows and a decision."""
    rows = cost_test.run_cost_test([fixcase1, fixcase2], ["model-a", "model-b"], run_case=_runner)
    config = Config(model_prices=PRICES)
    report = cost_test.render_markdown(rows, ["model-a", "model-b"], config, date(2026, 11, 19), "abc123")
    assert "commit `abc123`" in report
    assert "| `model-b` | 3.00 | 15.00 |" in report
    # model-a: 0.02 per case -> 60 runs = 1.20; model-b: 0.06 per case -> 3.60
    assert "$1.20 |" in report and "$3.60 |" in report
    assert "| `model-a` | FIXCASE2 |" in report
    assert "Chosen model: _Kapil fills in_" in report
    assert "feature_parser, search" in report


def test_price_problems_flags_missing_and_zero() -> None:
    """Missing or zero prices are reported before any money is spent."""
    config = Config(model_prices={"model-a": {"input": 1.0, "output": 5.0}, "model-z": {"input": 0, "output": 0}})
    problems = cost_test.price_problems(config, ["model-a", "model-b", "model-z"])
    assert len(problems) == 2
    assert any("model-b" in p and "no price" in p for p in problems)
    assert any("model-z" in p and "zero" in p for p in problems)


def test_main_refuses_without_key_or_prices(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No key or zero prices: the script stops before running anything."""
    case = str(Path(__file__).parent / "fixtures" / "cases" / "FIXCASE1.json")
    out = tmp_path / "model_choice.md"
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    assert cost_test.main([case, "--out", str(out)]) == 1
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("PATENTSCOUT_MODEL_PRICES", json.dumps({"claude-haiku-5-5": {"input": 0, "output": 0}}))
    assert cost_test.main([case, "--out", str(out)]) == 1
    assert not out.exists()


def test_run_case_switches_model_and_restores_env(
    monkeypatch: pytest.MonkeyPatch, fixcase1: TestCase
) -> None:
    """Agents see the requested model during the run; the environment is restored after."""
    seen = {}

    def fake_build_graph(checkpointer):
        def invoke(state, thread):
            seen["model"] = os.environ.get("PATENTSCOUT_MODEL")
            seen["thread"] = thread["configurable"]["thread_id"]
            return state.model_dump()

        return SimpleNamespace(invoke=invoke)

    monkeypatch.setattr(cost_test, "build_graph", fake_build_graph)
    monkeypatch.setenv("PATENTSCOUT_MODEL", "original-model")
    state, seconds = cost_test.run_case_with_model(fixcase1, "claude-sonnet-5-5")
    assert seen == {"model": "claude-sonnet-5-5", "thread": "cost-claude-sonnet-5-5-FIXCASE1"}
    assert os.environ["PATENTSCOUT_MODEL"] == "original-model"
    assert state.case_id == "FIXCASE1" and seconds >= 0
