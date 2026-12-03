"""Run one case from a test case file. Owner: Kapil.

Usage:
    python -m patentscout.run tests/fixtures/cases/FIXCASE1.json
    python -m patentscout.run tests/fixtures/cases/FIXCASE1.json \
        --review approve --reviewer "Name"

The first call runs the pipeline until it pauses for the human reviewer.
Re-running the same case reuses the saved checkpoint instead of recomputing.
The --review call records the decision and finishes the case.
"""

from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver

from patentscout.config import load_config
from patentscout.graph import build_graph
from patentscout.state import CaseState, ReviewDecision
from patentscout.testcase import case_state_from, load_testcase

logger = logging.getLogger(__name__)


def _checkpointer(data_dir: Path) -> SqliteSaver:
    """Open the SQLite checkpointer under DATA_DIR."""
    data_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        data_dir / "checkpoints.db", check_same_thread=False
    )
    return SqliteSaver(connection)


def _summarize(state: CaseState, paused_for_review: bool) -> None:
    """Log a short, human-readable summary of where the case stands."""
    logger.info("case: %s | status: %s", state.case_id, state.status)
    if state.early_stop.triggered:
        logger.info("early stop: %s", state.early_stop.reason)
    if state.errors:
        for error in state.errors:
            logger.info("error in %s: %s", error.agent, error.message)
    logger.info(
        "features: %d | candidates: %d | matches: %d",
        len(state.features),
        len(state.candidates),
        len(state.matches),
    )
    if state.red_team is not None:
        logger.info("likeliest blocker: %s", state.red_team.blocker_patent_id)
    if state.report is not None:
        logger.info(
            "report: %d statements, status %s",
            len(state.report.statements),
            state.report.status,
        )
    if paused_for_review:
        logger.info(
            "Paused for the human reviewer. Finish with: "
            "python -m patentscout.run <case file> --review approve|override "
            "--reviewer <name>"
        )


def main(argv: list[str] | None = None) -> int:
    """Run or resume one case; return a process exit code."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Run one PatentAshikk case.")
    parser.add_argument("case_file", help="Path to a test case JSON file")
    parser.add_argument(
        "--review",
        choices=["approve", "override"],
        help="Record the reviewer decision on a paused case and finish it",
    )
    parser.add_argument("--reviewer", default="reviewer", help="Reviewer name")
    parser.add_argument("--notes", default="", help="Reviewer notes")
    args = parser.parse_args(argv)

    config = load_config()
    testcase = load_testcase(args.case_file)
    graph = build_graph(_checkpointer(config.data_dir))
    thread = {"configurable": {"thread_id": testcase.case_id}}

    snapshot = graph.get_state(thread)
    saved = bool(snapshot.values)
    paused = saved and bool(snapshot.next)

    if args.review:
        if not paused:
            logger.error("No saved case is paused for review; run it first.")
            return 1
        decision = ReviewDecision(
            reviewer=args.reviewer,
            decision=args.review,
            notes=args.notes,
            timestamp=datetime.now(timezone.utc),
        )
        graph.update_state(
            thread, {"review": decision.model_dump(mode="json")}, as_node="gate"
        )
        values = graph.invoke(None, thread)
    elif paused:
        logger.info("Case %s is saved and paused; reusing saved results.", testcase.case_id)
        values = snapshot.values
    elif saved:
        logger.info("Case %s is already finished; reusing saved results.", testcase.case_id)
        values = snapshot.values
    else:
        values = graph.invoke(case_state_from(testcase), thread)

    state = CaseState.model_validate(values)
    final_snapshot = graph.get_state(thread)
    _summarize(state, paused_for_review=bool(final_snapshot.next))
    return 0


if __name__ == "__main__":
    sys.exit(main())
