"""Memorization check (proposal section 5.5). Owner: Kapil.

"Because the cutoff can't stop the model from remembering, we also ask the
model, with no search tools, to name prior art for each test case and report
how often it names a cited patent."

One model call per case and phrasing, no tools. Code extracts the patent
numbers and compares them with the case's examiner-cited patents. Results are
saved per call and reused on a rerun; the cost counts toward the budget cap.
Limitation: only examiner-cited patents inside the collection are known by
number, so naming a cited patent outside the collection is not detected.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from string import Template
from typing import AbstractSet, Mapping, Sequence

from patentscout.eval.cases import PHRASINGS, Phrasing, invention_text
from patentscout.eval.runner import Budget
from patentscout.llm import LLMClient, LLMError, read_prompt
from patentscout.safety import wrap_untrusted
from patentscout.state import PatentRecord
from patentscout.testcase import TestCase

logger = logging.getLogger(__name__)

AGENT = "memorization_check"
_NUMBER = re.compile(r"\d[\d,]{4,10}\d")


@dataclass
class MemoRecord:
    """What the model named from memory for one case and phrasing."""

    case_id: str
    phrasing: Phrasing
    status: str
    named: list[str] = field(default_factory=list)
    named_cited: list[str] = field(default_factory=list)
    named_in_collection: int = 0
    cost: float = 0.0
    error: str = ""


def extract_numbers(text: str) -> list[str]:
    """Patent numbers in the answer, normalized: no US prefix, commas or kind code."""
    start, end = text.find("{"), text.rfind("}")
    items: list[str] = [text]
    if start != -1 and end > start:
        try:
            raw = json.loads(text[start : end + 1]).get("patent_numbers")
        except (json.JSONDecodeError, AttributeError):
            raw = None
        if isinstance(raw, list):
            items = [str(x) for x in raw]
    numbers: list[str] = []
    for item in items:
        for match in _NUMBER.findall(item):
            number = match.replace(",", "").lstrip("0")
            if number and number not in numbers:
                numbers.append(number)
    return numbers


def check_one(
    case: TestCase,
    phrasing: Phrasing,
    text: str,
    llm: LLMClient,
    collection_ids: AbstractSet[str],
) -> MemoRecord:
    """Ask the model once, with no tools, and compare its answer with the answer key."""
    user = Template(read_prompt("memorization_user")).substitute(
        cutoff_date=case.filing_date.isoformat(),
        invention=wrap_untrusted(text, "invention text"),
    )
    try:
        answer, usage = llm.complete(AGENT, read_prompt("memorization"), user)
    except LLMError as error:
        return MemoRecord(case.case_id, phrasing, "failed", error=str(error))
    named = extract_numbers(answer)
    cited = set(case.examiner_cited_ids_in_collection)
    return MemoRecord(
        case.case_id,
        phrasing,
        "done",
        named=named,
        named_cited=[n for n in named if n in cited],
        named_in_collection=sum(1 for n in named if n in collection_ids),
        cost=usage.cost,
    )


def run_memorization(
    cases: Sequence[TestCase],
    llm: LLMClient,
    test_patents: Mapping[str, PatentRecord],
    collection_ids: AbstractSet[str],
    budget: Budget,
    directory: Path,
    phrasings: Sequence[Phrasing] = PHRASINGS,
) -> list[MemoRecord]:
    """Run the check on every case and phrasing, reusing saved answers."""
    records = []
    for case in cases:
        for phrasing in phrasings:
            path = directory / "memorization" / f"{case.case_id}__{phrasing}.json"
            if path.exists():
                saved = MemoRecord(**json.loads(path.read_text(encoding="utf-8")))
                if saved.status == "done":
                    records.append(saved)
                    continue
            text = invention_text(case, phrasing, test_patents)
            if text is None:
                record = MemoRecord(case.case_id, phrasing, "no_input", error="test patent not in the collection")
            elif budget.exhausted():
                record = MemoRecord(case.case_id, phrasing, "skipped_budget", error="budget cap reached (D16)")
            else:
                record = check_one(case, phrasing, text, llm, collection_ids)
                budget.add(record.cost)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(asdict(record), indent=1), encoding="utf-8")
            records.append(record)
    return records


def memorization_rate(records: Sequence[MemoRecord]) -> tuple[int, int]:
    """(answers that named at least one examiner-cited patent, answers checked)."""
    done = [r for r in records if r.status == "done"]
    return sum(1 for r in done if r.named_cited), len(done)
