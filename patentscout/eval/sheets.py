"""Hand-check sheets and the ratings file (proposal section 5.2). Owner: Kapil.

Three measures need people, not code, to judge them:
- Feature-match accuracy: a seeded sample of PatentAshikk's feature-to-patent
  matches per domain, labelled correct or incorrect by the case owner.
- Valid misses: a seeded sample, per case, of patents PatentAshikk put in its
  top 20 that the examiner did not cite, labelled relevant yes or no.
- Report usefulness: Siddharth's 1-5 ratings in results/usefulness_ratings.csv.

Sheets are written one per case owner under DATA_DIR/eval_runs/<run id>/sheets/
(they quote patent text, so they stay outside git) and read back from there.
An unlabelled row is not counted; a measure with no labels yet is n/a.
"""

from __future__ import annotations

import csv
import random
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from patentscout.eval.measures import top_ids
from patentscout.eval.runner import RunRecord
from patentscout.state import CaseState, FeatureMatch, PatentRecord
from patentscout.testcase import TestCase
from patentscout.tools.retrieval import first_independent_claim

PatentGetter = Callable[[list[str]], Mapping[str, PatentRecord]]

FEATURE_SHEET = "feature_match"
MISSES_SHEET = "valid_misses"
FEATURE_COLUMNS = [
    "item_id", "case_id", "phrasing", "feature_id", "feature_text", "patent_id",
    "patent_title", "verdict", "quote", "quote_verified", "claim_text", "label", "notes",
]
MISSES_COLUMNS = [
    "item_id", "case_id", "test_title", "test_abstract", "found_patent_id",
    "found_title", "found_abstract", "found_first_claim", "relevant", "notes",
]
_LABELS = {
    FEATURE_SHEET: ("label", {"correct", "c", "yes", "y"}, {"incorrect", "wrong", "i", "no", "n"}),
    MISSES_SHEET: ("relevant", {"yes", "y", "relevant"}, {"no", "n", "not relevant"}),
}


def _owner_file(directory: Path, kind: str, owner: str) -> Path:
    """One sheet per case owner."""
    safe = re.sub(r"[^A-Za-z0-9]+", "_", owner).strip("_") or "unassigned"
    return directory / f"{kind}_{safe}.csv"


def _write(directory: Path, kind: str, columns: list[str], rows_by_owner: Mapping[str, list[dict]]) -> list[Path]:
    """Write the sheets; never overwrite one that may already hold labels."""
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for owner, rows in sorted(rows_by_owner.items()):
        path = _owner_file(directory, kind, owner)
        if path.exists():
            continue
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
        written.append(path)
    return written


def _done_patentscout(records: Sequence[RunRecord]) -> list[tuple[RunRecord, CaseState]]:
    """PatentAshikk runs that finished, with their states, in a fixed order."""
    done = [(r, r.state) for r in records if r.system == "patentscout" and r.status == "done" and r.state]
    return sorted(done, key=lambda pair: (pair[0].case_id, pair[0].phrasing))


def _claim_for(match: FeatureMatch, patent: Optional[PatentRecord]) -> str:
    """The quoted claim's text, else the first independent claim."""
    if patent is None:
        return ""
    numbered = {c.number: c.text for c in patent.claims}
    return numbered.get(match.claim_number or -1) or first_independent_claim(patent.claims)


def export_feature_sheets(
    records: Sequence[RunRecord],
    cases: Mapping[str, TestCase],
    get_patents: PatentGetter,
    per_domain: int,
    seed: int,
    directory: Path,
) -> list[Path]:
    """Sample PatentAshikk's feature matches per domain and write one sheet per owner."""
    pool: dict[str, list[tuple[RunRecord, CaseState, FeatureMatch]]] = defaultdict(list)
    for record, state in _done_patentscout(records):
        for match in state.matches:
            pool[cases[record.case_id].domain].append((record, state, match))
    rng = random.Random(seed)
    chosen = [
        item for domain in sorted(pool) for item in rng.sample(pool[domain], min(per_domain, len(pool[domain])))
    ]
    patents = get_patents(sorted({match.patent_id for _, _, match in chosen}))
    rows: dict[str, list[dict]] = defaultdict(list)
    for record, state, match in chosen:
        features = {f.feature_id: f.text for f in state.features}
        patent = patents.get(match.patent_id)
        rows[cases[record.case_id].owner].append(
            {
                "item_id": f"{record.case_id}|{record.phrasing}|{match.feature_id}|{match.patent_id}",
                "case_id": record.case_id,
                "phrasing": record.phrasing,
                "feature_id": match.feature_id,
                "feature_text": features.get(match.feature_id, ""),
                "patent_id": match.patent_id,
                "patent_title": patent.title if patent else "",
                "verdict": match.verdict,
                "quote": match.quote or "",
                "quote_verified": match.quote_verified,
                "claim_text": _claim_for(match, patent),
                "label": "",
                "notes": "",
            }
        )
    return _write(directory, FEATURE_SHEET, FEATURE_COLUMNS, rows)


def export_miss_sheets(
    records: Sequence[RunRecord],
    cases: Mapping[str, TestCase],
    get_patents: PatentGetter,
    per_case: int,
    top_k: int,
    seed: int,
    directory: Path,
) -> list[Path]:
    """Sample found-but-not-cited patents per case and write one sheet per owner."""
    found: dict[str, list[str]] = defaultdict(list)
    for record, state in _done_patentscout(records):
        case = cases[record.case_id]
        cited = set(case.examiner_cited_ids_in_collection) | {case.patent_id}
        for pid in top_ids(state, top_k):
            if pid not in cited and pid not in found[case.case_id]:
                found[case.case_id].append(pid)
    rng = random.Random(seed)
    chosen = {cid: rng.sample(ids, min(per_case, len(ids))) for cid, ids in sorted(found.items())}
    patents = get_patents(sorted({pid for ids in chosen.values() for pid in ids}))
    rows: dict[str, list[dict]] = defaultdict(list)
    for case_id, ids in chosen.items():
        case = cases[case_id]
        for pid in ids:
            patent = patents.get(pid)
            rows[case.owner].append(
                {
                    "item_id": f"{case_id}|{pid}",
                    "case_id": case_id,
                    "test_title": case.title,
                    "test_abstract": case.abstract,
                    "found_patent_id": pid,
                    "found_title": patent.title if patent else "",
                    "found_abstract": patent.abstract if patent else "",
                    "found_first_claim": first_independent_claim(patent.claims) if patent else "",
                    "relevant": "",
                    "notes": "",
                }
            )
    return _write(directory, MISSES_SHEET, MISSES_COLUMNS, rows)


@dataclass
class LabelTally:
    """Labels read back from the returned sheets."""

    positive: int = 0
    negative: int = 0
    unlabelled: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def share(self) -> Optional[float]:
        """Share labelled positive among labelled rows; None when none are labelled."""
        labelled = self.positive + self.negative
        return self.positive / labelled if labelled else None


def read_labels(directory: Path, kind: str) -> LabelTally:
    """Count correct/incorrect (or relevant yes/no) labels in every sheet of one kind."""
    column, yes, no = _LABELS[kind]
    tally = LabelTally()
    for path in sorted(directory.glob(f"{kind}_*.csv")):
        with open(path, newline="", encoding="utf-8") as handle:
            for line, row in enumerate(csv.DictReader(handle), start=2):
                value = (row.get(column) or "").strip().lower()
                if not value:
                    tally.unlabelled += 1
                elif value in yes:
                    tally.positive += 1
                elif value in no:
                    tally.negative += 1
                else:
                    tally.problems.append(f"{path.name} line {line}: unknown {column} {value!r}")
    return tally


@dataclass
class Ratings:
    """Report usefulness ratings (1 to 5)."""

    count: int = 0
    mean: Optional[float] = None
    by_rater_type: dict[str, tuple[int, float]] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def read_ratings(path: Path) -> Optional[Ratings]:
    """Read results/usefulness_ratings.csv; None when the file does not exist yet."""
    if not path.exists():
        return None
    ratings = Ratings()
    groups: dict[str, list[int]] = defaultdict(list)
    with open(path, newline="", encoding="utf-8") as handle:
        for line, row in enumerate(csv.DictReader(handle), start=2):
            raw = (row.get("rating") or "").strip()
            if not raw.isdigit() or not 1 <= int(raw) <= 5:
                ratings.problems.append(f"line {line}: rating {raw!r} is not 1 to 5")
                continue
            groups[(row.get("rater_type") or "unspecified").strip() or "unspecified"].append(int(raw))
    values = [v for group in groups.values() for v in group]
    if values:
        ratings.count = len(values)
        ratings.mean = sum(values) / len(values)
        ratings.by_rater_type = {k: (len(v), sum(v) / len(v)) for k, v in sorted(groups.items())}
    return ratings
