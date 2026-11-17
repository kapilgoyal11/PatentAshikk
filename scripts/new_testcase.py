"""Create a test case file from a candidate row, showing only the abstract.

Owner: Kapil. Usage:
    python scripts/new_testcase.py testcases/candidates/<file>.csv <patent_id>

The candidate CSV needs the columns: patent_id, domain, owner, title,
abstract, filing_date, examiner_cited_ids_in_collection (semicolon-separated),
examiner_cited_outside_count.

The script writes testcases/<domain>/<patent_id>.json with an empty
plain_english_rewrite and prints ONLY the abstract, so the writer never sees
the claims (proposal section 5.2). Fill in the rewrite by hand, then run
scripts/validate_testcases.py.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from patentscout.testcase import TestCase  # noqa: E402


def _find_row(csv_path: Path, patent_id: str) -> dict[str, str]:
    """Return the candidate row for `patent_id`, or exit with an error."""
    with open(csv_path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get("patent_id", "").strip() == patent_id:
                return row
    sys.exit(f"patent_id {patent_id} not found in {csv_path}")


def main(argv: list[str] | None = None) -> int:
    """Create the case file and print only the abstract."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidates_csv", help="Candidate list CSV")
    parser.add_argument("patent_id", help="Patent to turn into a test case")
    parser.add_argument(
        "--out-dir", default=str(REPO_ROOT / "testcases"), help="testcases/ root"
    )
    args = parser.parse_args(argv)

    row = _find_row(Path(args.candidates_csv), args.patent_id)
    cited = [
        p.strip()
        for p in row.get("examiner_cited_ids_in_collection", "").split(";")
        if p.strip()
    ]
    case = TestCase(
        case_id=row["patent_id"],
        domain=row["domain"].strip(),  # type: ignore[arg-type]
        owner=row.get("owner", "").strip(),
        patent_id=row["patent_id"].strip(),
        filing_date=row["filing_date"].strip(),  # type: ignore[arg-type]
        title=row["title"].strip(),
        abstract=row["abstract"].strip(),
        plain_english_rewrite="",
        examiner_cited_ids_in_collection=cited,
        examiner_cited_outside_count=int(
            row.get("examiner_cited_outside_count", "0") or 0
        ),
        notes="",
    )
    out_dir = Path(args.out_dir) / case.domain
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{case.patent_id}.json"
    if out_path.exists():
        sys.exit(f"{out_path} already exists; not overwriting")
    out_path.write_text(
        json.dumps(case.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8"
    )

    print(f"Wrote {out_path}")
    print()
    print("Write the plain-English rewrite from THIS ABSTRACT ONLY.")
    print("Do not open the patent's claims.")
    print()
    print(case.abstract)
    return 0


if __name__ == "__main__":
    sys.exit(main())
