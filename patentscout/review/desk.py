"""Review desk: the logic behind the review screen. Owner: Siddharth.

Proposal section 5.1, human oversight: every case pauses before the `review`
node of the graph, whether it stopped early (checkpoint 1), finished with a
draft report (checkpoint 2), or failed in an agent (status `needs_review`).
The desk lists those paused cases, shows everything the reviewer needs, saves
the reviewer's decision as a `ReviewDecision`, and resumes the graph from its
checkpoint so the case completes.

The desk uses the same SQLite checkpoint file as `patentscout.run`, so a case
started from the command line shows up on the screen and the other way round.
No Streamlit here: `app.py` is the thin screen on top, so this logic is tested
without widgets.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import date, datetime, timezone
from typing import Any, Literal, NamedTuple, Optional

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import BaseModel
from langgraph.checkpoint.sqlite import SqliteSaver

from patentscout.agents.comparison import render_table
from patentscout.agents.report_writer import render_markdown
from patentscout import state as state_module
from patentscout.config import Config
from patentscout.graph import build_graph
from patentscout.state import CaseState, ReviewDecision

logger = logging.getLogger(__name__)

CHECKPOINT_FILE = "checkpoints.db"
# The graph saves only the data contracts in patentscout.state. Registering them
# keeps checkpoint loading strict: any other type in the file is refused.
SAVED_TYPES = [
    (state_module.__name__, name)
    for name, value in vars(state_module).items()
    if isinstance(value, type) and issubclass(value, BaseModel) and value.__module__ == state_module.__name__
]
REVIEW_NODE = "review"
CASE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

PauseKind = Literal["needs_review", "early_stop", "final_report"]

KIND_LABELS: dict[str, str] = {
    "needs_review": "Needs attention: an agent failed or flagged the case",
    "early_stop": "Stopped early (checkpoint 1)",
    "final_report": "Draft report awaiting approval (checkpoint 2)",
}


class ReviewError(ValueError):
    """A review action that cannot be carried out, with a reason for the reviewer."""


class QueueItem(NamedTuple):
    """One case paused for the reviewer."""

    case_id: str
    kind: PauseKind
    reason: str
    state: CaseState


class Section(NamedTuple):
    """One titled block of the case view, as markdown."""

    title: str
    body: str


def pause_kind(state: CaseState) -> tuple[PauseKind, str]:
    """Say why a paused case is waiting for the reviewer, in plain words."""
    if state.status == "needs_review":
        if state.errors:
            reason = "; ".join(f"{e.agent}: {e.message}" for e in state.errors)
        else:
            reason = "Marked for review with no error recorded."
        return "needs_review", reason
    if state.early_stop.triggered:
        return "early_stop", state.early_stop.reason or "Stopped early with no reason recorded."
    return "final_report", "The draft report is ready for approval."


def _cell(text: str) -> str:
    """Make text safe for one markdown table cell."""
    return " ".join(text.split()).replace("|", "\\|")


def _features(state: CaseState) -> str:
    """The features, one per line."""
    if not state.features:
        return "_No features were extracted._"
    return "\n".join(f"- **{f.feature_id}**: {_cell(f.text)}" for f in state.features)


def _candidates(state: CaseState, limit: int) -> str:
    """The top candidates by search rank."""
    if not state.candidates:
        return "_No candidates were found._"
    rows = sorted(state.candidates, key=lambda c: c.rank)[:limit]
    lines = ["| Rank | Patent | Score | Features matched | Method |", "|---|---|---|---|---|"]
    lines += [
        f"| {c.rank} | {c.patent_id} | {c.score:.3f} | "
        f"{', '.join(c.matched_feature_ids) or '-'} | {c.method} |"
        for c in rows
    ]
    return "\n".join(lines)


def _red_team(state: CaseState) -> str:
    """The Red Team finding."""
    finding = state.red_team
    if finding is None:
        return "_The Red Team did not run on this case._"
    lines = [
        f"- **Likeliest blocker:** {finding.blocker_patent_id or 'none'}",
        f"- **Covers every feature:** {'yes' if finding.covers_all_features else 'no'}",
        f"- **Extra search used:** {'yes' if finding.extra_search_used else 'no'}",
        "",
        finding.reasoning or "_No reasoning recorded._",
    ]
    return "\n".join(lines)


def _errors(state: CaseState) -> str:
    """Every recorded error."""
    if not state.errors:
        return "_None._"
    return "\n".join(
        f"- {e.timestamp:%Y-%m-%d %H:%M} UTC, **{e.agent}**: {_cell(e.message)}"
        for e in state.errors
    )


def _decision(state: CaseState) -> str:
    """The saved reviewer decision."""
    review = state.review
    if review is None:
        return "_No decision yet._"
    return "\n".join(
        [
            f"- **Decision:** {review.decision}",
            f"- **Reviewer:** {review.reviewer}",
            f"- **When:** {review.timestamp:%Y-%m-%d %H:%M} UTC",
            f"- **Notes:** {review.notes or '-'}",
        ]
    )


def case_sections(state: CaseState, candidate_limit: int) -> list[Section]:
    """Everything the reviewer sees for one case, in reading order."""
    stop = state.early_stop
    return [
        Section("Invention", state.invention_text),
        Section("Cutoff date", f"Only patents filed before {state.cutoff_date:%Y-%m-%d} were searched."),
        Section("Early stop", stop.reason if stop.triggered else "_No early stop._"),
        Section("Errors", _errors(state)),
        Section("Features", _features(state)),
        Section("Top candidates", _candidates(state, candidate_limit)),
        Section("Comparison table", render_table(state)),
        Section("Red Team finding", _red_team(state)),
        Section("Draft report", render_markdown(state)),
        Section("Reviewer decision", _decision(state)),
    ]


class ReviewDesk:
    """The review queue, case view, decision and new-case submission for one graph."""

    def __init__(self, graph: Any, checkpointer: Any):
        """Wrap a compiled graph and the checkpointer it saves cases in."""
        self.graph = graph
        self.checkpointer = checkpointer

    @classmethod
    def open(cls, config: Config) -> "ReviewDesk":
        """Open the desk on DATA_DIR/checkpoints.db, the file `patentscout.run` uses."""
        config.data_dir.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(config.data_dir / CHECKPOINT_FILE, check_same_thread=False)
        checkpointer = SqliteSaver(
            connection, serde=JsonPlusSerializer(allowed_msgpack_modules=SAVED_TYPES)
        )
        return cls(build_graph(checkpointer), checkpointer)

    @staticmethod
    def _thread(case_id: str) -> dict:
        """The LangGraph config for one case."""
        return {"configurable": {"thread_id": case_id}}

    def case_ids(self) -> list[str]:
        """Every saved case id, sorted."""
        ids = {
            item.config["configurable"]["thread_id"]
            for item in self.checkpointer.list(None)
        }
        return sorted(ids)

    def load(self, case_id: str) -> tuple[Optional[CaseState], bool]:
        """Return the saved case and whether it is paused for review."""
        snapshot = self.graph.get_state(self._thread(case_id))
        if not snapshot.values:
            return None, False
        return CaseState.model_validate(snapshot.values), REVIEW_NODE in snapshot.next

    def queue(self) -> list[QueueItem]:
        """Every case paused for the reviewer, failures first, then early stops, then reports."""
        order = {"needs_review": 0, "early_stop": 1, "final_report": 2}
        items = []
        for case_id in self.case_ids():
            state, paused = self.load(case_id)
            if state is None or not paused:
                continue
            kind, reason = pause_kind(state)
            items.append(QueueItem(case_id, kind, reason, state))
        return sorted(items, key=lambda item: (order[item.kind], item.case_id))

    def finished(self) -> list[CaseState]:
        """Every case the reviewer has already decided."""
        done = []
        for case_id in self.case_ids():
            state, paused = self.load(case_id)
            if state is not None and not paused and state.review is not None:
                done.append(state)
        return done

    def submit(self, case_id: str, invention_text: str, cutoff_date: date) -> CaseState:
        """Run a new invention description end to end until it pauses for review."""
        case_id = case_id.strip()
        text = invention_text.strip()
        if not CASE_ID_PATTERN.match(case_id):
            raise ReviewError(
                "The case id must start with a letter or digit and use only letters, "
                "digits, dots, dashes or underscores (at most 64 characters)."
            )
        if not text:
            raise ReviewError("The invention description is empty.")
        if case_id in self.case_ids():
            raise ReviewError(f"Case {case_id} already exists. Pick another id.")
        start = CaseState(case_id=case_id, invention_text=text, cutoff_date=cutoff_date)
        values = self.graph.invoke(start, self._thread(case_id))
        state = CaseState.model_validate(values)
        logger.info("Submitted case %s: status %s", case_id, state.status)
        return state

    def decide(
        self,
        case_id: str,
        reviewer: str,
        decision: Literal["approve", "override"],
        notes: str = "",
        now: Optional[datetime] = None,
    ) -> CaseState:
        """Save the reviewer's decision and resume the graph so the case completes."""
        state, paused = self.load(case_id)
        if state is None:
            raise ReviewError(f"No saved case {case_id}.")
        if not paused:
            raise ReviewError(f"Case {case_id} is not waiting for review.")
        if not reviewer.strip():
            raise ReviewError("Enter the reviewer's name.")
        if decision == "override" and not notes.strip():
            raise ReviewError("An override needs notes saying what is wrong and why.")
        record = ReviewDecision(
            reviewer=reviewer.strip(),
            decision=decision,
            notes=notes.strip(),
            timestamp=now or datetime.now(timezone.utc),
        )
        thread = self._thread(case_id)
        self.graph.update_state(thread, {"review": record.model_dump(mode="json")}, as_node="gate")
        final = CaseState.model_validate(self.graph.invoke(None, thread))
        logger.info("Case %s %s by %s", case_id, decision, record.reviewer)
        return final
