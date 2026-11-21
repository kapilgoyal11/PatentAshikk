"""Run every case, both phrasings, on every system. Owner: Kapil.

- Each run is saved as JSON under DATA_DIR/eval_runs/<run id>/runs/ as soon as
  it finishes. A rerun with the same run id reuses every run already done,
  and retries failed or skipped ones.
- The budget cap (D16) is checked before every new run. Once the cost spent
  in this run id reaches the cap, the remaining runs are recorded as skipped,
  not run. A single run can overshoot the cap; the cap stops the next one.
- An exception inside a system is recorded on that run; it never stops the
  evaluation.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Mapping, Optional, Sequence

from patentscout.config import Config
from patentscout.eval.cases import PHRASINGS, Phrasing, initial_state, invention_text
from patentscout.eval.systems import SystemRunner
from patentscout.state import CaseState, PatentRecord
from patentscout.testcase import TestCase

logger = logging.getLogger(__name__)

RunStatus = Literal["done", "failed", "skipped_budget", "no_input"]
EVAL_RUNS_DIRNAME = "eval_runs"


class BudgetNotSetError(RuntimeError):
    """Raised when a real evaluation starts without a budget cap (D16)."""


@dataclass
class Budget:
    """Money spent in one run id against the cap (D16)."""

    cap: float
    spent: float = 0.0

    def exhausted(self) -> bool:
        """Whether no new paid run may start."""
        return self.spent >= self.cap

    def add(self, cost: float) -> None:
        """Count money spent."""
        self.spent += cost


@dataclass
class RunRecord:
    """One run: a case, a phrasing, a system, and what happened."""

    case_id: str
    phrasing: Phrasing
    system: str
    status: RunStatus
    seconds: float = 0.0
    cost: float = 0.0
    error: str = ""
    state: Optional[CaseState] = field(default=None, repr=False)

    def to_json(self) -> str:
        """Serialize for the run file."""
        return json.dumps(
            {
                "case_id": self.case_id,
                "phrasing": self.phrasing,
                "system": self.system,
                "status": self.status,
                "seconds": self.seconds,
                "cost": self.cost,
                "error": self.error,
                "state": self.state.model_dump(mode="json") if self.state else None,
            },
            indent=1,
        )

    @classmethod
    def from_json(cls, text: str) -> "RunRecord":
        """Read a saved run file."""
        raw = json.loads(text)
        state = CaseState.model_validate(raw["state"]) if raw.get("state") else None
        return cls(
            case_id=raw["case_id"],
            phrasing=raw["phrasing"],
            system=raw["system"],
            status=raw["status"],
            seconds=raw.get("seconds", 0.0),
            cost=raw.get("cost", 0.0),
            error=raw.get("error", ""),
            state=state,
        )


def eval_dir(config: Config, run_id: str) -> Path:
    """Where one run id's raw files live: DATA_DIR/eval_runs/<run id> (outside git)."""
    return config.data_dir / EVAL_RUNS_DIRNAME / run_id


def run_path(directory: Path, case_id: str, phrasing: str, system: str) -> Path:
    """The saved file for one run."""
    return directory / "runs" / system / f"{case_id}__{phrasing}.json"


def load_saved(path: Path) -> Optional[RunRecord]:
    """A saved run, or None when there is none."""
    return RunRecord.from_json(path.read_text(encoding="utf-8")) if path.exists() else None


def _execute(runner: SystemRunner, state: CaseState) -> tuple[Optional[CaseState], float, str]:
    """Run one system; never raise. Returns the state, seconds and an error message."""
    start = time.monotonic()
    try:
        result = runner(state)
    except Exception as error:  # one broken run must not stop the evaluation
        logger.warning("Run %s failed: %s", state.case_id, error)
        return None, time.monotonic() - start, f"{type(error).__name__}: {error}"
    return result, time.monotonic() - start, ""


def run_one(
    case: TestCase,
    phrasing: Phrasing,
    system: str,
    runner: SystemRunner,
    test_patents: Mapping[str, PatentRecord],
    budget: Budget,
    directory: Path,
) -> RunRecord:
    """Run, reuse or skip one case-phrasing-system run, and save it."""
    path = run_path(directory, case.case_id, phrasing, system)
    saved = load_saved(path)
    if saved is not None and saved.status == "done":
        return saved
    text = invention_text(case, phrasing, test_patents)
    if text is None:
        record = RunRecord(case.case_id, phrasing, system, "no_input", error="test patent not in the collection")
    elif budget.exhausted():
        record = RunRecord(case.case_id, phrasing, system, "skipped_budget", error="budget cap reached (D16)")
    else:
        state, seconds, error = _execute(runner, initial_state(case, phrasing, text))
        cost = sum(u.cost for u in state.usage) if state else 0.0
        budget.add(cost)
        status: RunStatus = "done" if state is not None else "failed"
        record = RunRecord(case.case_id, phrasing, system, status, seconds, cost, error, state)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.to_json(), encoding="utf-8")
    return record


def spent_so_far(directory: Path) -> float:
    """Cost of every run already saved under this run id."""
    runs = directory / "runs"
    if not runs.exists():
        return 0.0
    return sum(RunRecord.from_json(p.read_text(encoding="utf-8")).cost for p in runs.rglob("*.json"))


def run_evaluation(
    cases: Sequence[TestCase],
    systems: Mapping[str, SystemRunner],
    test_patents: Mapping[str, PatentRecord],
    budget: Budget,
    directory: Path,
    phrasings: Sequence[Phrasing] = PHRASINGS,
) -> list[RunRecord]:
    """Every case, every phrasing, every system, in a fixed order."""
    if budget.cap <= 0:
        raise BudgetNotSetError(
            "Set PATENTSCOUT_BUDGET_CAP_USD (D16) from docs/model_choice.md before a real run."
        )
    records = []
    for case in cases:
        for phrasing in phrasings:
            for name, runner in systems.items():
                record = run_one(case, phrasing, name, runner, test_patents, budget, directory)
                logger.info("%s %s %s: %s", case.case_id, phrasing, name, record.status)
                records.append(record)
    return records
