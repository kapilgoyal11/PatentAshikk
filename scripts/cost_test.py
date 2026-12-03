"""Model cost test (D6). Owner: Kapil.

Usage (on your own machine):
    python scripts/cost_test.py testcases/chemistry/A.json testcases/medical/B.json ...
    python scripts/cost_test.py <cases...> --models claude-haiku-5-5 claude-sonnet-5-5

Runs the same cases through the PatentAshikk pipeline once per candidate model,
fresh each time (no saved results reused), up to the reviewer checkpoint, on
each case's plain-English rewrite. Sums tokens, cost and seconds per case from
the UsageRecords and writes docs/model_choice.md. Kapil reads the saved
outputs, picks the model, and fills in the decision section.

Before a real run:
- ANTHROPIC_API_KEY in .env (D15).
- Real prices for every model in PATENTSCOUT_MODEL_PRICES, from the provider's
  pricing page. The script refuses to run with missing or zero prices.
- DATA_DIR/collection.parquet and DATA_DIR/index (scripts/build_index.py).
Each case's final state is saved to DATA_DIR/cost_test/<model>/<case_id>.json
so the outputs can be compared for quality. Nothing here goes in git.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from langgraph.checkpoint.memory import MemorySaver  # noqa: E402

from patentscout.config import Config, load_config  # noqa: E402
from patentscout.graph import build_graph  # noqa: E402
from patentscout.state import CaseState  # noqa: E402
from patentscout.testcase import TestCase, case_state_from, load_testcase  # noqa: E402

DEFAULT_MODELS = ["claude-haiku-5-5", "claude-sonnet-5-5"]
DEFAULT_OUT = REPO_ROOT / "docs" / "model_choice.md"
FULL_EVAL_PATENTSCOUT_RUNS = 60  # proposal 5.2: 30 cases, each run twice

CaseRunner = Callable[[TestCase, str], tuple[CaseState, float]]


@dataclass
class CaseCost:
    """Tokens, cost and time for one case on one model."""

    model: str
    case_id: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost: float
    model_seconds: float
    wall_seconds: float
    status: str
    early_stop: bool
    errors: int
    agents: list[str]


def summarize(model: str, state: CaseState, wall_seconds: float) -> CaseCost:
    """Sum one finished case's UsageRecords."""
    return CaseCost(
        model=model,
        case_id=state.case_id,
        calls=len(state.usage),
        input_tokens=sum(u.input_tokens for u in state.usage),
        output_tokens=sum(u.output_tokens for u in state.usage),
        cost=sum(u.cost for u in state.usage),
        model_seconds=sum(u.seconds for u in state.usage),
        wall_seconds=wall_seconds,
        status=state.status,
        early_stop=state.early_stop.triggered,
        errors=len(state.errors),
        agents=sorted({u.agent for u in state.usage}),
    )


def run_case_with_model(testcase: TestCase, model: str) -> tuple[CaseState, float]:
    """Run one case fresh on `model`; agents read the model from the environment."""
    previous = os.environ.get("PATENTSCOUT_MODEL")
    os.environ["PATENTSCOUT_MODEL"] = model
    try:
        graph = build_graph(MemorySaver())
        thread = {"configurable": {"thread_id": f"cost-{model}-{testcase.case_id}"}}
        start = time.monotonic()
        values = graph.invoke(case_state_from(testcase), thread)
        return CaseState.model_validate(values), time.monotonic() - start
    finally:
        if previous is None:
            os.environ.pop("PATENTSCOUT_MODEL", None)
        else:
            os.environ["PATENTSCOUT_MODEL"] = previous


def run_cost_test(
    testcases: Sequence[TestCase],
    models: Sequence[str],
    run_case: CaseRunner = run_case_with_model,
    save_dir: Optional[Path] = None,
) -> list[CaseCost]:
    """Run every case on every model and collect one CaseCost per pair."""
    rows = []
    for model in models:
        for testcase in testcases:
            state, wall = run_case(testcase, model)
            rows.append(summarize(model, state, wall))
            if save_dir is not None:
                out = save_dir / model / f"{testcase.case_id}.json"
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(state.model_dump_json(indent=2), encoding="utf-8")
    return rows


def price_problems(config: Config, models: Sequence[str]) -> list[str]:
    """List models whose prices are missing or zero in config."""
    problems = []
    for model in models:
        prices = config.price_for(model)
        if prices is None:
            problems.append(f"{model}: no price in PATENTSCOUT_MODEL_PRICES")
        elif prices["input"] <= 0 or prices["output"] <= 0:
            problems.append(f"{model}: price is zero; fill in the real price")
    return problems


def _git_commit() -> str:
    """Short hash of the current commit, or 'unknown'."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _model_totals(rows: Sequence[CaseCost], model: str) -> dict[str, float]:
    """Totals and per-case averages for one model."""
    mine = [r for r in rows if r.model == model]
    count = len(mine) or 1
    cost = sum(r.cost for r in mine)
    return {
        "cases": len(mine),
        "calls": sum(r.calls for r in mine),
        "input_tokens": sum(r.input_tokens for r in mine),
        "output_tokens": sum(r.output_tokens for r in mine),
        "cost": cost,
        "avg_cost": cost / count,
        "avg_model_seconds": sum(r.model_seconds for r in mine) / count,
        "avg_wall_seconds": sum(r.wall_seconds for r in mine) / count,
        "errors": sum(1 for r in mine if r.errors),
        "early_stops": sum(1 for r in mine if r.early_stop),
    }


def render_markdown(
    rows: Sequence[CaseCost],
    models: Sequence[str],
    config: Config,
    run_date: date,
    commit: str,
) -> str:
    """Write the model_choice.md report from the cost rows."""
    lines = [
        "# Model choice (D6)",
        "",
        f"Generated by `scripts/cost_test.py` on {run_date.isoformat()} at commit "
        f"`{commit}`. Each case ran fresh on each model, on its plain-English "
        "rewrite, up to the reviewer checkpoint.",
        "",
        "## Prices used (USD per million tokens)",
        "",
        "Source and date of these prices: _Kapil fills in (provider pricing page, date checked)_.",
        "",
        "| Model | Input | Output |",
        "|---|---|---|",
    ]
    for model in models:
        prices = config.price_for(model) or {"input": 0.0, "output": 0.0}
        lines.append(f"| `{model}` | {prices['input']:.2f} | {prices['output']:.2f} |")
    lines += [
        "",
        "## Totals per model",
        "",
        "| Model | Cases | Model calls | Input tokens | Output tokens | Total cost | "
        "Cost per case | Model s per case | Wall s per case | Cases with errors | Early stops | "
        "Projected cost, 60 PatentAshikk runs |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for model in models:
        t = _model_totals(rows, model)
        lines.append(
            f"| `{model}` | {t['cases']} | {t['calls']} | {t['input_tokens']} | "
            f"{t['output_tokens']} | ${t['cost']:.4f} | ${t['avg_cost']:.4f} | "
            f"{t['avg_model_seconds']:.1f} | {t['avg_wall_seconds']:.1f} | {t['errors']} | "
            f"{t['early_stops']} | ${t['avg_cost'] * FULL_EVAL_PATENTSCOUT_RUNS:.2f} |"
        )
    agents = sorted({a for r in rows for a in r.agents})
    lines += [
        "",
        f"Agents that made model calls in this run: {', '.join(agents) or 'none'}. "
        "Agents still stubbed at the time of the run make no model calls, so the "
        "full pipeline will cost more. The 60-run projection covers PatentAshikk only, "
        "not the single-model baseline or the memorization check.",
        "",
        "## Per case",
        "",
        "| Model | Case | Calls | Input tokens | Output tokens | Cost | Model s | Wall s | "
        "Status | Early stop | Errors |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| `{r.model}` | {r.case_id} | {r.calls} | {r.input_tokens} | {r.output_tokens} | "
            f"${r.cost:.4f} | {r.model_seconds:.1f} | {r.wall_seconds:.1f} | {r.status} | "
            f"{'yes' if r.early_stop else 'no'} | {r.errors} |"
        )
    lines += [
        "",
        "## Decision",
        "",
        "Chosen model: _Kapil fills in_.",
        "",
        "Why: _compare cost and time above with the quality of the saved outputs in "
        "DATA_DIR/cost_test/ (features found, candidates, quotes verified)_.",
        "",
        "Budget cap per evaluation run (D16): _Kapil sets from the projection above_.",
        "",
    ]
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    """Check prerequisites, run the cost test, and write docs/model_choice.md."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="+", help="Test case JSON files")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    config = load_config()
    if not config.anthropic_api_key:
        print("ANTHROPIC_API_KEY is not set in .env; the cost test needs real model calls.")
        return 1
    problems = price_problems(config, args.models)
    if problems:
        print("Fix the prices in PATENTSCOUT_MODEL_PRICES first:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    testcases = [load_testcase(path) for path in args.cases]
    rows = run_cost_test(
        testcases, args.models, save_dir=config.data_dir / "cost_test"
    )
    report = render_markdown(rows, args.models, config, date.today(), _git_commit())
    Path(args.out).write_text(report, encoding="utf-8")
    print(f"Wrote {args.out}. Saved outputs in {config.data_dir / 'cost_test'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
