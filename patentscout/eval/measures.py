"""The proposal's section 5.2 measures, computed in code. Owner: Kapil.

Per run (one case, one phrasing, one system), from the saved CaseState:
- Recall in top 20: share of the case's examiner-cited patents in the
  collection that appear in ranks 1 to top_k. For PatentAshikk these are the
  Search agent's ranks; patents the Red Team's extra search appended (ranks
  above top_k) are counted separately as `extra_search_found`.
- Hit: at least one examiner-cited patent in the top 20.
- Quote accuracy: share of quotes in the comparison table that the quote
  checker finds word for word in that patent's claims (re-checked here, not
  taken from the agent's own flag).
- Blocker: the named most-likely blocker is examiner-cited. A run that names
  no blocker counts as a miss; whether one was named is reported too.
- Citation accuracy: share of report statements that trace back to a quoted
  patent passage (Karan's citation checker).
- Time and cost: wall-clock minutes and the summed UsageRecord cost.

A measure that does not apply is None and is written "n/a": keyword search
has no quotes, blocker or report, and a PatentAshikk agent that is still a
stub produces nothing worth scoring. Stub detection reads the agent module's
docstring, so the measure starts working when the real agent is merged,
with no harness change.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import ModuleType
from typing import Mapping, Optional, Sequence

from patentscout.agents import red_team, report_writer
from patentscout.state import CaseState, PatentRecord
from patentscout.testcase import TestCase
from patentscout.tools.citation_checker import check_report
from patentscout.tools.quote_checker import check_quote

SYSTEMS = ("keyword", "single_model", "patentscout")


def is_stub(module: ModuleType) -> bool:
    """Whether an agent module is still the foundation stub."""
    return "STUB" in (module.__doc__ or "")


@dataclass
class RunMeasures:
    """Every per-run measure; None means n/a."""

    cited_in_collection: int
    cited_outside_collection: int
    cited_found: Optional[int]
    recall: Optional[float]
    hit: Optional[bool]
    extra_search_found: Optional[int]
    quotes_total: Optional[int]
    quotes_matching: Optional[int]
    quote_accuracy: Optional[float]
    blocker_named: Optional[bool]
    blocker_hit: Optional[bool]
    statements_total: Optional[int]
    statements_traced: Optional[int]
    citation_accuracy: Optional[float]
    minutes: float
    cost: float
    errors: int


def top_ids(state: CaseState, top_k: int) -> list[str]:
    """Patent ids ranked 1 to top_k, in rank order."""
    ranked = sorted((c for c in state.candidates if c.rank <= top_k), key=lambda c: c.rank)
    return [c.patent_id for c in ranked]


def _share(part: int, whole: int) -> Optional[float]:
    """part / whole, or None when whole is 0."""
    return part / whole if whole else None


def measure_run(
    state: CaseState,
    case: TestCase,
    system: str,
    collection: Mapping[str, PatentRecord],
    top_k: int,
    seconds: float,
) -> RunMeasures:
    """Compute every measure for one finished run."""
    cited = set(case.examiner_cited_ids_in_collection)
    found = cited & set(top_ids(state, top_k))
    extra_ids = {c.patent_id for c in state.candidates if c.rank > top_k}
    keyword = system == "keyword"

    quotes = [m for m in state.matches if m.quote]
    matching = sum(
        1
        for m in quotes
        if m.patent_id in collection and check_quote(m.quote or "", collection[m.patent_id]).found
    )
    quotes_apply = not keyword

    blocker_applies = not keyword and not (system == "patentscout" and is_stub(red_team))
    blocker = state.red_team.blocker_patent_id if state.red_team else None

    report_applies = not keyword and not (system == "patentscout" and is_stub(report_writer))
    statements = state.report.statements if state.report else []
    traced = sum(r.traced for r in check_report(statements, dict(collection)).statements)

    return RunMeasures(
        cited_in_collection=len(cited),
        cited_outside_collection=case.examiner_cited_outside_count,
        cited_found=len(found),
        recall=_share(len(found), len(cited)),
        hit=bool(found) if cited else None,
        extra_search_found=len(cited & extra_ids) if system == "patentscout" else None,
        quotes_total=len(quotes) if quotes_apply else None,
        quotes_matching=matching if quotes_apply else None,
        quote_accuracy=_share(matching, len(quotes)) if quotes_apply else None,
        blocker_named=(blocker is not None) if blocker_applies else None,
        blocker_hit=(blocker in cited) if blocker_applies else None,
        statements_total=len(statements) if report_applies else None,
        statements_traced=traced if report_applies else None,
        citation_accuracy=_share(traced, len(statements)) if report_applies else None,
        minutes=seconds / 60,
        cost=sum(u.cost for u in state.usage),
        errors=len(state.errors),
    )


@dataclass
class Aggregate:
    """Measures over a group of runs (a domain, or everything); None means n/a."""

    runs_done: int
    mean_recall: Optional[float]
    pooled_recall: Optional[float]
    hit_rate: Optional[float]
    extra_search_found: Optional[int]
    quote_accuracy: Optional[float]
    blocker_named: Optional[int]
    blocker_accuracy: Optional[float]
    citation_accuracy: Optional[float]
    mean_minutes: Optional[float]
    mean_cost: Optional[float]
    total_cost: float


def _total(values: Sequence[Optional[int]]) -> Optional[int]:
    """Sum of the values that apply, or None when none apply."""
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def aggregate(measures: Sequence[RunMeasures]) -> Aggregate:
    """Combine runs. Recall is shown both per-case-averaged and pooled over patents."""
    recalls = [m.recall for m in measures if m.recall is not None]
    hits = [m.hit for m in measures if m.hit is not None]
    blocker = [m.blocker_hit for m in measures if m.blocker_hit is not None]
    found, cited = _total([m.cited_found for m in measures]), sum(m.cited_in_collection for m in measures)
    quotes_ok, quotes = _total([m.quotes_matching for m in measures]), _total([m.quotes_total for m in measures])
    traced, statements = _total([m.statements_traced for m in measures]), _total([m.statements_total for m in measures])
    count = len(measures)
    return Aggregate(
        runs_done=count,
        mean_recall=sum(recalls) / len(recalls) if recalls else None,
        pooled_recall=_share(found or 0, cited) if found is not None else None,
        hit_rate=sum(hits) / len(hits) if hits else None,
        extra_search_found=_total([m.extra_search_found for m in measures]),
        quote_accuracy=_share(quotes_ok, quotes) if quotes_ok is not None and quotes else None,
        blocker_named=sum(bool(m.blocker_named) for m in measures) if blocker else None,
        blocker_accuracy=sum(blocker) / len(blocker) if blocker else None,
        citation_accuracy=_share(traced, statements) if traced is not None and statements else None,
        mean_minutes=sum(m.minutes for m in measures) / count if count else None,
        mean_cost=sum(m.cost for m in measures) / count if count else None,
        total_cost=sum(m.cost for m in measures),
    )
