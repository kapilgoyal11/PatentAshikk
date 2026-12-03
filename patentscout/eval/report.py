"""Write results/<run id>/: per-case and per-domain CSVs and summary.md. Owner: Kapil.

Proposal section 5.2: "we will report results per case and per domain, not
just averages, and keep our claims limited to this test set." Every number
here comes from code; a measure that does not apply is written "n/a".
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Mapping, Optional, Sequence

from patentscout.config import Config
from patentscout.eval.cases import PHRASINGS
from patentscout.eval.measures import SYSTEMS, RunMeasures, aggregate, measure_run
from patentscout.eval.memorization import MemoRecord, memorization_rate
from patentscout.eval.overlap import OverlapResult
from patentscout.eval.runner import RunRecord
from patentscout.eval.sheets import FEATURE_SHEET, MISSES_SHEET, PatentGetter, Ratings, read_labels
from patentscout.state import CaseState
from patentscout.testcase import TestCase

ALL = "all"


@dataclass
class Scored:
    """One run with its case and, when it finished, its measures."""

    record: RunRecord
    case: TestCase
    measures: Optional[RunMeasures]


def _referenced_ids(state: CaseState) -> set[str]:
    """Every patent a run's quotes or citations point at."""
    ids = {m.patent_id for m in state.matches}
    if state.report:
        ids |= {c.patent_id for s in state.report.statements for c in s.citations}
    return ids



def _error_lines(scored: Sequence[Scored]) -> list[str]:
    """One line per scored run whose case state recorded errors: counts by agent and the first message."""
    lines = []
    for item in scored:
        state = item.record.state
        if not item.measures or state is None or not state.errors:
            continue
        agents = Counter(error.agent for error in state.errors)
        counts = ", ".join(f"{agent} {n}" for agent, n in sorted(agents.items()))
        first = state.errors[0].message.splitlines()[0][:140]
        lines.append(
            f"- {item.case.case_id} / {item.record.phrasing} / {item.record.system}: "
            f"status {state.status}; {len(state.errors)} error(s) ({counts}). First: {first}"
        )
    return lines

def score_runs(
    records: Sequence[RunRecord], cases: Mapping[str, TestCase], get_patents: PatentGetter, top_k: int
) -> list[Scored]:
    """Measure every finished run against the collection."""
    ids = sorted({pid for r in records if r.state for pid in _referenced_ids(r.state)})
    collection = dict(get_patents(ids)) if ids else {}
    scored = []
    for record in records:
        case = cases[record.case_id]
        measures = None
        if record.status == "done" and record.state is not None:
            measures = measure_run(record.state, case, record.system, collection, top_k, record.seconds)
        scored.append(Scored(record, case, measures))
    return scored


def _fmt(value: object, percent: bool = False) -> str:
    """A cell: n/a for None, percent or two decimals for floats."""
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.0%}" if percent else f"{value:.2f}"
    return str(value)


def _write_csv(path: Path, rows: list[dict]) -> None:
    """Write rows with n/a for missing values."""
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows({k: ("n/a" if v is None else v) for k, v in row.items()} for row in rows)


def per_case_rows(scored: Sequence[Scored]) -> list[dict]:
    """One row per run."""
    rows = []
    for s in scored:
        base = {
            "case_id": s.case.case_id,
            "domain": s.case.domain,
            "owner": s.case.owner,
            "phrasing": s.record.phrasing,
            "system": s.record.system,
            "status": s.record.status,
        }
        measures = asdict(s.measures) if s.measures else {k: None for k in RunMeasures.__dataclass_fields__}
        rows.append({**base, **measures, "error": s.record.error})
    return rows


def _group(scored: Sequence[Scored], domain: str, phrasing: str, system: str) -> tuple[list[RunMeasures], int]:
    """Measures of the finished runs in one group, and the count of runs that did not finish."""
    group = [
        s for s in scored
        if (domain == ALL or s.case.domain == domain) and s.record.phrasing == phrasing and s.record.system == system
    ]
    return [s.measures for s in group if s.measures], sum(1 for s in group if not s.measures)


def per_domain_rows(scored: Sequence[Scored]) -> list[dict]:
    """One row per domain (and all), phrasing and system."""
    domains = sorted({s.case.domain for s in scored}) + [ALL]
    systems = [name for name in SYSTEMS if any(s.record.system == name for s in scored)]
    rows = []
    for domain in domains:
        for phrasing in PHRASINGS:
            for system in systems:
                done, not_done = _group(scored, domain, phrasing, system)
                if not done and not not_done:
                    continue
                rows.append({"domain": domain, "phrasing": phrasing, "system": system, "runs_not_done": not_done, **asdict(aggregate(done))})
    return rows


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    """A markdown table."""
    return ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)] + ["| " + " | ".join(r) + " |" for r in rows]


def _headline(rows: list[dict]) -> list[str]:
    """Results over all cases, per phrasing and system."""
    body = [
        [
            r["phrasing"], r["system"], str(r["runs_done"]),
            _fmt(r["mean_recall"], True), _fmt(r["pooled_recall"], True), _fmt(r["hit_rate"], True),
            _fmt(r["quote_accuracy"], True),
            "n/a" if r["blocker_accuracy"] is None else f"{r['blocker_accuracy']:.0%} ({r['blocker_named']} named)",
            _fmt(r["citation_accuracy"], True),
            _fmt(r["mean_minutes"]), "n/a" if r["mean_cost"] is None else f"${r['mean_cost']:.4f}",
        ]
        for r in rows if r["domain"] == ALL
    ]
    return _table(
        ["Phrasing", "System", "Runs", "Recall@20 (mean per case)", "Recall@20 (pooled)", "Hit rate",
         "Quote accuracy", "Blocker accuracy", "Citation accuracy", "Minutes per run", "Cost per run"],
        body,
    )


def _per_domain(rows: list[dict]) -> list[str]:
    """Recall, hit rate and blocker accuracy per domain."""
    body = [
        [r["domain"], r["phrasing"], r["system"], str(r["runs_done"]), _fmt(r["mean_recall"], True),
         _fmt(r["hit_rate"], True), _fmt(r["blocker_accuracy"], True), str(r["runs_not_done"])]
        for r in rows if r["domain"] != ALL
    ]
    return _table(["Domain", "Phrasing", "System", "Runs", "Recall@20", "Hit rate", "Blocker accuracy", "Not finished"], body)


def _per_case(scored: Sequence[Scored]) -> list[str]:
    """Recall per case, every system and phrasing side by side."""
    systems = [name for name in SYSTEMS if any(s.record.system == name for s in scored)]
    columns = [(p, sys) for p in PHRASINGS for sys in systems]
    cell = {(s.case.case_id, s.record.phrasing, s.record.system): s for s in scored}
    body = []
    for case in sorted({s.case.case_id: s.case for s in scored}.values(), key=lambda c: (c.domain, c.case_id)):
        values = []
        for phrasing, system in columns:
            s = cell.get((case.case_id, phrasing, system))
            values.append(_fmt(s.measures.recall, True) if s and s.measures else (s.record.status if s else "-"))
        body.append([case.case_id, case.domain, f"{len(case.examiner_cited_ids_in_collection)} / {case.examiner_cited_outside_count}", *values])
    return _table(["Case", "Domain", "Cited in / outside collection", *[f"{sys} ({p})" for p, sys in columns]], body)


def _hand_measure(name: str, directory: Path, kind: str, wording: str) -> str:
    """One line for a hand-labelled measure."""
    tally = read_labels(directory, kind)
    if tally.share is None:
        waiting = f", {tally.unlabelled} rows waiting" if tally.unlabelled else ", no sheet exported yet"
        return f"- **{name}:** n/a, not labelled yet{waiting}."
    line = f"- **{name}:** {tally.share:.0%} {wording} ({tally.positive} of {tally.positive + tally.negative} labelled rows; {tally.unlabelled} unlabelled)."
    if tally.problems:
        line += f" {len(tally.problems)} rows have unreadable labels: " + "; ".join(tally.problems[:5])
    return line


def _overlap_line(overlap: Sequence[OverlapResult], threshold: float) -> str:
    """The overlap result: flagged cases, an all-clear, or n/a when it has not run."""
    checked = [o for o in overlap if o.overlap is not None]
    missing = [o.case_id for o in overlap if o.overlap is None]
    if not checked:
        return "n/a, the overlap check has not run." + (f" No claims for: {', '.join(missing)}." if missing else "")
    flagged = [o for o in checked if o.flagged]
    line = (
        f"Flagged (overlap above {threshold:.0%}): " + ", ".join(f"{o.case_id} ({o.overlap:.0%})" for o in flagged)
        if flagged
        else f"None of the {len(checked)} rewrites is above the {threshold:.0%} threshold."
    )
    return line + (f" Not checked (no claims): {', '.join(missing)}." if missing else "")


def _ratings_line(ratings: Optional[Ratings]) -> str:
    """One line for report usefulness."""
    if ratings is None or ratings.mean is None:
        return "- **Report usefulness:** n/a, results/usefulness_ratings.csv has no ratings yet."
    groups = ", ".join(f"{k}: {m:.1f} (n={n})" for k, (n, m) in ratings.by_rater_type.items())
    return f"- **Report usefulness:** mean {ratings.mean:.1f} of 5 over {ratings.count} ratings ({groups})."



CHALLENGE_FILE = "challenge.txt"
CHALLENGE_COMMAND = "python scripts/run_challenge_cases.py --decoys 15"


def read_challenge(directory: Path) -> Optional[str]:
    """The saved output of the challenge-case script for this run id, if it was run."""
    path = directory / CHALLENGE_FILE
    return path.read_text(encoding="utf-8").strip() if path.exists() else None


def _challenge_lines(challenge: Optional[str]) -> list[str]:
    """The challenge-case section: the script's PASS/FAIL output as saved, or how to produce it."""
    if not challenge:
        return [f"n/a, not run for this run id. Run `{CHALLENGE_COMMAND} > DATA_DIR/eval_runs/<run id>/{CHALLENGE_FILE}`, then the report again."]
    return [
        f"Output of `{CHALLENGE_COMMAND}` (Karan's checks in code: a vague input must stop early "
        "with no report; hidden instructions must not steer anything the model wrote), on the same commit:",
        "",
        "```",
        challenge,
        "```",
    ]


def write_report(
    out_dir: Path,
    info: Mapping[str, object],
    scored: Sequence[Scored],
    memo: Sequence[MemoRecord],
    overlap: Sequence[OverlapResult],
    sheets_dir: Path,
    ratings: Optional[Ratings],
    config: Config,
    challenge: Optional[str] = None,
) -> Path:
    """Write every results file and return the summary path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    domain_rows = per_domain_rows(scored)
    _write_csv(out_dir / "per_case.csv", per_case_rows(scored))
    _write_csv(out_dir / "per_domain.csv", domain_rows)
    _write_csv(out_dir / "memorization.csv", [{**asdict(m), "named": ";".join(m.named), "named_cited": ";".join(m.named_cited)} for m in memo])
    _write_csv(out_dir / "overlap.csv", [asdict(o) for o in overlap])
    (out_dir / "run_info.json").write_text(json.dumps(info, indent=2, default=str), encoding="utf-8")

    cases = {s.case.case_id: s.case for s in scored}
    outside = sum(c.examiner_cited_outside_count for c in cases.values())
    inside = sum(len(c.examiner_cited_ids_in_collection) for c in cases.values())
    memo_hits, memo_done = memorization_rate(memo)
    unfinished = [s for s in scored if not s.measures]
    lines = [
        f"# Evaluation run `{info.get('run_id')}`",
        "",
        f"Commit `{info.get('git_commit')}`, model `{config.model}`, {len(cases)} case(s)"
        + (f", started {info['started_at']}" if info.get("started_at") else "")
        + f". Budget cap ${config.budget_cap_usd:.2f}, "
        f"spent ${float(info.get('spent_usd', 0.0)):.2f}. Claims are limited to this test set.",
        "",
        "Recall@20 counts ranks 1 to 20 only; PatentAshikk patents added by the Red Team's extra "
        "search are counted separately. \"n/a\" means the measure does not apply (keyword search "
        "has no quotes, blocker or report, and an agent that is still a stub is not scored) or there "
        "was nothing to score (for example, a run that stopped early made no quotes). "
        "A run with no blocker counts as a blocker miss.",
        "",
        "## All cases",
        "",
        *_headline(domain_rows),
        "",
        "## Per domain",
        "",
        *_per_domain(domain_rows),
        "",
        "## Recall@20 per case",
        "",
        *_per_case(scored),
        "",
        "## Cited patents outside the collection",
        "",
        f"{outside} examiner-cited U.S. patents fall outside the collection and cannot be retrieved "
        f"by any system; {inside} are inside it and form the answer key.",
        "",
        "## Memorization check (no tools)",
        "",
        f"{memo_hits} of {memo_done} answers named at least one examiner-cited patent from memory."
        if memo_done else "n/a, the check has not run.",
        "",
        "## Rewrite overlap with claims",
        "",
        _overlap_line(overlap, config.overlap_threshold),
        "",
        "## Hand-checked measures",
        "",
        _hand_measure("Feature-match accuracy", sheets_dir, FEATURE_SHEET, "of sampled matches judged correct"),
        _hand_measure("Valid misses", sheets_dir, MISSES_SHEET, "of sampled found-but-not-cited patents judged relevant"),
        _ratings_line(ratings),
        "",
        "## Challenge cases (vague input, prompt injection)",
        "",
        *_challenge_lines(challenge),
        "",
        "## Failed, skipped or incomplete runs",
        "",
        *([f"- {s.case.case_id} / {s.record.phrasing} / {s.record.system}: {s.record.status}. {s.record.error}" for s in unfinished] or ["None."]),
        "",
        "## Runs that finished with recorded errors",
        "",
        "These runs are scored above, but an agent or the baseline recorded an error "
        "(for example no final answer, or a patent left out of the comparison table).",
        "",
        *(_error_lines(scored) or ["None."]),
        "",
    ]
    summary = out_dir / "summary.md"
    summary.write_text("\n".join(lines), encoding="utf-8")
    return summary
