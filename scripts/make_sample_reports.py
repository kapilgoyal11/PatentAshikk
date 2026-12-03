"""Render the sample novelty reports from saved evaluation runs. Owner: Siddharth.

Usage:
    python scripts/make_sample_reports.py --run-id <run id> [--cases ID ID ID]
        [--phrasing rewrite] [--out results/sample_reports]

The proposal lists three sample novelty reports as a deliverable, one per
domain. This script reads the PatentAshikk runs the evaluation saved under
DATA_DIR/eval_runs/<run id>/runs/patentscout/ and writes:

- results/sample_reports/<case id>.md: the report exactly as the review screen
  shows it (`report_writer.render_markdown`), followed by the evidence behind
  it: the features, the comparison table with verified quotes, and the Red
  Team finding;
- results/sample_reports/README.md: which runs were used and why.

No model call. Nothing is rewritten: every word comes from the saved run.

Case choice. With --cases, those runs are used. Without it, the script picks
one run per domain from the plain-English phrasing (the realistic input), in
this order of preference: a finished run with a report that has statements
and did not stop early; then the most examiner-cited patents found in the top
results; then the fewest recorded errors; then the most report statements;
then the lowest case id. The README records the reason for every pick, so the
choice can be checked.

The reports come from evaluation runs, which are not reviewed by a person, so
they are labeled as unreviewed drafts.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import NamedTuple, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from patentscout.agents.comparison import render_table  # noqa: E402
from patentscout.agents.report_writer import render_markdown  # noqa: E402
from patentscout.config import Config, load_config  # noqa: E402
from patentscout.eval.cases import EVAL_DOMAINS, PHRASINGS, load_eval_cases  # noqa: E402
from patentscout.eval.runner import RunRecord, eval_dir, load_saved, run_path  # noqa: E402
from patentscout.state import CaseState  # noqa: E402
from patentscout.testcase import TestCase  # noqa: E402

logger = logging.getLogger(__name__)

SYSTEM = "patentscout"
DEFAULT_OUT = REPO_ROOT / "results" / "sample_reports"


class Pick(NamedTuple):
    """One saved run chosen for a sample report, with the facts behind the choice."""

    case: TestCase
    record: RunRecord
    cited_found: int
    reason: str


def cited_found(case: TestCase, state: CaseState, top_k: int) -> int:
    """How many examiner-cited patents in the collection appear in the top results."""
    top = {c.patent_id for c in sorted(state.candidates, key=lambda c: c.rank)[:top_k]}
    return len(top & set(case.examiner_cited_ids_in_collection))


def usable(record: Optional[RunRecord]) -> bool:
    """A finished run with a report that has at least one statement and no early stop."""
    return (
        record is not None
        and record.status == "done"
        and record.state is not None
        and record.state.report is not None
        and bool(record.state.report.statements)
        and not record.state.early_stop.triggered
    )


def _reason(case: TestCase, state: CaseState, found: int, chosen_by: str) -> str:
    """Plain-words reason for a pick, for the README."""
    total = len(case.examiner_cited_ids_in_collection)
    return (
        f"{chosen_by}; {found} of {total} examiner-cited patents in the top results, "
        f"{len(state.report.statements) if state.report else 0} report statements, "
        f"{len(state.errors)} recorded errors"
    )


def pick_runs(
    cases: Sequence[TestCase],
    run_dir: Path,
    phrasing: str,
    top_k: int,
    case_ids: Optional[Sequence[str]] = None,
) -> tuple[list[Pick], list[str]]:
    """Choose the runs to render; return the picks and problems found."""
    problems: list[str] = []
    by_id = {c.case_id: c for c in cases}
    if case_ids:
        picks = []
        for case_id in case_ids:
            case = by_id.get(case_id)
            if case is None:
                problems.append(f"{case_id}: no evaluation case with this id")
                continue
            record = load_saved(run_path(run_dir, case_id, phrasing, SYSTEM))
            if record is None or record.state is None:
                problems.append(f"{case_id}: no finished {SYSTEM} run for phrasing {phrasing}")
                continue
            if not usable(record):
                problems.append(f"{case_id}: run has no report statements or stopped early; rendered anyway")
            found = cited_found(case, record.state, top_k)
            picks.append(Pick(case, record, found, _reason(case, record.state, found, "chosen by hand")))
        return picks, problems

    picks = []
    for domain in EVAL_DOMAINS:
        options = []
        for case in (c for c in cases if c.domain == domain):
            record = load_saved(run_path(run_dir, case.case_id, phrasing, SYSTEM))
            if usable(record):
                options.append((case, record, cited_found(case, record.state, top_k)))
        if not options:
            problems.append(f"{domain}: no usable {SYSTEM} run for phrasing {phrasing}")
            continue
        case, record, found = min(
            options,
            key=lambda o: (-o[2], len(o[1].state.errors), -len(o[1].state.report.statements), o[0].case_id),
        )
        picks.append(Pick(case, record, found, _reason(case, record.state, found, f"best {domain} run")))
    return picks, problems


def _features(state: CaseState) -> str:
    """The features as a list."""
    if not state.features:
        return "_No features were extracted._"
    return "\n".join(f"- **{f.feature_id}**: {' '.join(f.text.split())}" for f in state.features)


def _red_team(state: CaseState) -> str:
    """The Red Team finding."""
    finding = state.red_team
    if finding is None:
        return "_The Red Team did not run._"
    return "\n".join(
        [
            f"- **Likeliest blocker:** {finding.blocker_patent_id or 'none'}",
            f"- **Covers every feature:** {'yes' if finding.covers_all_features else 'no'}",
            "",
            finding.reasoning or "_No reasoning recorded._",
        ]
    )


def render_sample(pick: Pick, run_id: str, phrasing: str) -> str:
    """One sample report file: header, the report, then the evidence behind it."""
    state = pick.record.state
    case = pick.case
    total = len(case.examiner_cited_ids_in_collection)
    header = [
        f"> Sample report from evaluation run `{run_id}`, case {case.case_id} ({case.domain}, "
        f"{phrasing} phrasing). Evaluation runs are not reviewed by a person, so this is an "
        "unreviewed draft.",
        f"> Test patent: {case.title}. Search limited to patents filed before "
        f"{state.cutoff_date:%Y-%m-%d}. Examiner-cited patents found in the top results: "
        f"{pick.cited_found} of {total}. Run time {pick.record.seconds / 60:.1f} min, cost "
        f"${pick.record.cost:.4f}.",
        "",
    ]
    evidence = [
        "",
        "---",
        "",
        "## Evidence behind this report",
        "",
        "### Invention as given to the system",
        "",
        " ".join(state.invention_text.split()),
        "",
        "### Features",
        "",
        _features(state),
        "",
        "### Comparison table",
        "",
        render_table(state),
        "",
        "### Red Team finding",
        "",
        _red_team(state),
    ]
    if state.errors:
        evidence += ["", "### Recorded errors", ""]
        evidence += [f"- **{e.agent}**: {' '.join(e.message.split())}" for e in state.errors]
    return "\n".join(header + [render_markdown(state)] + evidence) + "\n"


def render_index(picks: Sequence[Pick], run_id: str, phrasing: str, problems: Sequence[str]) -> str:
    """The README for the sample reports folder."""
    lines = [
        "# Sample novelty reports",
        "",
        f"Rendered by `scripts/make_sample_reports.py` from evaluation run `{run_id}`, "
        f"system `{SYSTEM}`, {phrasing} phrasing. Every word comes from the saved runs; "
        "no model was called to make these files. They are unreviewed drafts.",
        "",
        "| Case | Domain | Report | Why this run |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {p.case.case_id} | {p.case.domain} | [{p.case.case_id}.md]({p.case.case_id}.md) | {p.reason} |"
        for p in picks
    ]
    if problems:
        lines += ["", "## Problems", ""] + [f"- {p}" for p in problems]
    return "\n".join(lines) + "\n"


def make_sample_reports(
    config: Config,
    run_id: str,
    out_dir: Path,
    phrasing: str = "rewrite",
    case_ids: Optional[Sequence[str]] = None,
    cases: Optional[Sequence[TestCase]] = None,
) -> tuple[list[Path], list[str]]:
    """Write the sample reports and README; return the files written and problems found."""
    run_dir = eval_dir(config, run_id)
    if not (run_dir / "runs" / SYSTEM).is_dir():
        return [], [f"no saved {SYSTEM} runs in {run_dir / 'runs' / SYSTEM}"]
    picks, problems = pick_runs(cases or load_eval_cases(), run_dir, phrasing, config.top_k, case_ids)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for pick in picks:
        path = out_dir / f"{pick.case.case_id}.md"
        path.write_text(render_sample(pick, run_id, phrasing), encoding="utf-8")
        written.append(path)
    index = out_dir / "README.md"
    index.write_text(render_index(picks, run_id, phrasing, problems), encoding="utf-8")
    written.append(index)
    return written, problems


def main(argv: Optional[list[str]] = None) -> int:
    """Parse arguments, write the files, print what happened."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Render sample novelty reports from saved runs.")
    parser.add_argument("--run-id", required=True, help="Evaluation run id, e.g. full")
    parser.add_argument("--cases", nargs="*", help="Case ids to render (default: best run per domain)")
    parser.add_argument("--phrasing", choices=PHRASINGS, default="rewrite")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output folder")
    args = parser.parse_args(argv)

    written, problems = make_sample_reports(
        load_config(), args.run_id, args.out, args.phrasing, args.cases
    )
    for path in written:
        print(f"wrote {path}")
    for problem in problems:
        print(f"problem: {problem}")
    return 0 if written and not any(p.startswith("no saved") for p in problems) else 1


if __name__ == "__main__":
    sys.exit(main())
