"""Command line for the evaluation harness. Owner: Kapil.

Usage (on your own machine, with the collection, index, API key, prices and
budget cap in .env):
    python -m patentscout.eval run --run-id v1 --cases testcases/medical/A.json ...
    python -m patentscout.eval run --run-id full
    python -m patentscout.eval report --run-id v1

`run` runs every case twice on all three systems, the memorization check and
the overlap check, writes results/<run id>/, and exports the hand-check
sheets to DATA_DIR/eval_runs/<run id>/sheets/. Rerunning the same run id
reuses finished runs. `report` rereads everything, including returned sheets
and the ratings file, and rewrites results/<run id>/ without any model call.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

from patentscout.agents.comparison import load_patents
from patentscout.config import Config, load_config
from patentscout.eval.cases import PHRASINGS, load_eval_cases
from patentscout.eval.memorization import MemoRecord, run_memorization
from patentscout.eval.overlap import check_rewrites
from patentscout.eval.report import read_challenge, score_runs, write_report
from patentscout.eval.runner import (
    Budget,
    BudgetNotSetError,
    RunRecord,
    eval_dir,
    run_evaluation,
    spent_so_far,
)
from patentscout.eval.sheets import export_feature_sheets, export_miss_sheets, read_ratings
from patentscout.eval.systems import default_systems
from patentscout.llm import LLMClient
from patentscout.tools.retrieval import IndexMismatchError, Retriever

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "results"
RATINGS_FILE = RESULTS_DIR / "usefulness_ratings.csv"


def git_commit() -> str:
    """Current commit, with '-dirty' when there are uncommitted changes."""
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{sha}-dirty" if dirty else sha


def config_snapshot(config: Config) -> dict:
    """Every setting except the API key."""
    snapshot = {k: (str(v) if isinstance(v, Path) else v) for k, v in dataclasses.asdict(config).items()}
    snapshot.pop("anthropic_api_key", None)
    return snapshot


def load_all_runs(directory: Path) -> list[RunRecord]:
    """Every saved run under one run id."""
    runs = directory / "runs"
    return [RunRecord.from_json(p.read_text(encoding="utf-8")) for p in sorted(runs.rglob("*.json"))] if runs.exists() else []


def load_all_memo(directory: Path) -> list[MemoRecord]:
    """Every saved memorization answer under one run id."""
    folder = directory / "memorization"
    return [MemoRecord(**json.loads(p.read_text(encoding="utf-8"))) for p in sorted(folder.glob("*.json"))] if folder.exists() else []


def patent_getter(config: Config):
    """Look up patents in the collection; an empty request returns nothing without reading it."""

    def get(patent_ids: list[str]) -> dict:
        """The patents that exist among `patent_ids`."""
        return load_patents(config, patent_ids) if patent_ids else {}

    return get


def build_report(run_id: str, config: Config, info: dict, cases_arg: Optional[Sequence[str]]) -> Path:
    """Score saved runs, export sheets, and write results/<run id>/ (no model calls)."""
    directory = eval_dir(config, run_id)
    records = load_all_runs(directory)
    known = {c.case_id: c for c in load_eval_cases(cases_arg)}
    records = [r for r in records if r.case_id in known]
    cases = [known[cid] for cid in sorted({r.case_id for r in records})] or list(known.values())
    get_patents = patent_getter(config)
    test_patents = get_patents([c.patent_id for c in cases])
    sheets_dir = directory / "sheets"
    export_feature_sheets(records, known, get_patents, config.eval_feature_sample_per_domain, config.eval_sample_seed, sheets_dir)
    export_miss_sheets(records, known, get_patents, config.eval_misses_per_case, config.top_k, config.eval_sample_seed, sheets_dir)
    info = {**info, "run_id": run_id, "spent_usd": spent_so_far(directory) + sum(m.cost for m in load_all_memo(directory))}
    return write_report(
        RESULTS_DIR / run_id,
        info,
        score_runs(records, known, get_patents, config.top_k),
        [m for m in load_all_memo(directory) if m.case_id in known],
        check_rewrites(cases, test_patents, config.overlap_threshold),
        sheets_dir,
        read_ratings(RATINGS_FILE),
        config,
        read_challenge(directory),
    )


def command_run(args: argparse.Namespace, config: Config) -> int:
    """Run the evaluation, then write the report."""
    if not config.anthropic_api_key:
        logger.info("ANTHROPIC_API_KEY is not set in .env; the evaluation needs real model calls.")
        return 1
    try:
        retriever = Retriever.load(config)
    except (FileNotFoundError, IndexMismatchError) as error:
        logger.info(f"Search index unavailable: {error}")
        return 1
    cases = load_eval_cases(args.cases)
    test_patents = patent_getter(config)([c.patent_id for c in cases])
    directory = eval_dir(config, args.run_id)
    budget = Budget(cap=config.budget_cap_usd, spent=spent_so_far(directory) + sum(m.cost for m in load_all_memo(directory)))
    systems = {k: v for k, v in default_systems(config, retriever).items() if k in args.systems}
    info = {"git_commit": git_commit(), "started_at": datetime.now(timezone.utc).isoformat(), "config": config_snapshot(config),
            "systems": list(systems), "phrasings": list(args.phrasings), "cases": [c.case_id for c in cases]}
    try:
        records = run_evaluation(cases, systems, test_patents, budget, directory, args.phrasings)
    except BudgetNotSetError as error:
        logger.error("%s", error)
        return 1
    if not args.skip_memorization:
        run_memorization(cases, LLMClient(config), test_patents, set(retriever.index.patent_ids), budget, directory, args.phrasings)
    summary = build_report(args.run_id, config, {**info, "finished_at": datetime.now(timezone.utc).isoformat()}, args.cases)
    skipped = sum(1 for r in records if r.status == "skipped_budget")
    logger.info(f"Wrote {summary}. Spent ${budget.spent:.2f} of ${budget.cap:.2f}." + (f" {skipped} runs skipped at the budget cap." if skipped else ""))
    logger.info(f"Hand-check sheets: {directory / 'sheets'}")
    return 0


def command_report(args: argparse.Namespace, config: Config) -> int:
    """Rewrite results/<run id>/ from saved runs, sheets and ratings."""
    info_path = RESULTS_DIR / args.run_id / "run_info.json"
    info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else {}
    summary = build_report(args.run_id, config, info, args.cases)
    logger.info(f"Wrote {summary}.")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    """Parse the command and run it."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="python -m patentscout.eval", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "report"):
        p = sub.add_parser(name)
        p.add_argument("--run-id", required=True)
        p.add_argument("--cases", nargs="+", help="Case files (default: every evaluation case)")
    run = sub.choices["run"]
    run.add_argument("--systems", nargs="+", default=["keyword", "single_model", "patentscout"], choices=["keyword", "single_model", "patentscout"])
    run.add_argument("--phrasings", nargs="+", default=list(PHRASINGS), choices=list(PHRASINGS))
    run.add_argument("--skip-memorization", action="store_true")
    args = parser.parse_args(argv)
    config = load_config()
    return command_run(args, config) if args.command == "run" else command_report(args, config)


if __name__ == "__main__":
    sys.exit(main())
