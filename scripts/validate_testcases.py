"""Validate every test case file. Owner: Kapil.

Usage:
    python scripts/validate_testcases.py [--cases-dir testcases]

Checks every testcases/**/*.json against the schema, checks case_id
uniqueness, and warns about empty rewrites. The word-overlap check against
claim text needs the built collection and runs in the evaluation stage;
this script validates structure so case files are right when committed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from pydantic import ValidationError  # noqa: E402

from patentscout.testcase import load_testcase  # noqa: E402


def validate_dir(cases_dir: Path) -> tuple[int, list[str]]:
    """Validate all case files under `cases_dir`; return (count, problems)."""
    problems: list[str] = []
    seen_ids: dict[str, Path] = {}
    paths = sorted(cases_dir.rglob("*.json"))
    for path in paths:
        try:
            case = load_testcase(path)
        except (ValidationError, ValueError) as error:
            problems.append(f"{path}: {error}")
            continue
        if case.case_id in seen_ids:
            problems.append(
                f"{path}: duplicate case_id {case.case_id} "
                f"(also in {seen_ids[case.case_id]})"
            )
        seen_ids[case.case_id] = path
        if not case.plain_english_rewrite.strip():
            problems.append(f"{path}: plain_english_rewrite is still empty")
    return len(paths), problems


def main(argv: list[str] | None = None) -> int:
    """Validate the case directory and report; nonzero exit on problems."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cases-dir", default=str(REPO_ROOT / "testcases"), help="Directory to check"
    )
    args = parser.parse_args(argv)
    cases_dir = Path(args.cases_dir)
    if not cases_dir.exists():
        print(f"{cases_dir} does not exist; nothing to validate")
        return 0
    count, problems = validate_dir(cases_dir)
    print(f"Checked {count} case file(s) under {cases_dir}")
    for problem in problems:
        print(f"PROBLEM: {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
