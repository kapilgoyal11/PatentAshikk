"""Every section 5.2 measure on a small hand-computed fixture."""

from __future__ import annotations

from datetime import date

import pytest

from patentscout.agents import report_writer
from patentscout.eval.measures import aggregate, is_stub, measure_run
from patentscout.state import (
    Candidate,
    CaseState,
    Citation,
    FeatureMatch,
    PatentRecord,
    RedTeamFinding,
    Report,
    ReportStatement,
    UsageRecord,
)
from patentscout.testcase import TestCase

REAL_QUOTE = "a thermal cutoff circuit connected to a cell stack"


def _case(cited: list[str], outside: int = 2) -> TestCase:
    """A case whose answer key is `cited`."""
    return TestCase(
        case_id="C1", domain="electronics", owner="Albarrak", patent_id="T1", filing_date=date(2021, 1, 1),
        title="t", abstract="a", plain_english_rewrite="r",
        examiner_cited_ids_in_collection=cited, examiner_cited_outside_count=outside,
    )


def _candidates(*ranked: str) -> list[Candidate]:
    """Candidates ranked in the order given."""
    return [Candidate(patent_id=p, rank=i, score=1.0, method="combined") for i, p in enumerate(ranked, start=1)]


def _state(**fields) -> CaseState:
    """A finished run's state."""
    return CaseState(case_id="C1__rewrite", invention_text="x", cutoff_date=date(2021, 1, 1), **fields)


def test_recall_hit_and_outside_count(collection_by_id: dict[str, PatentRecord]) -> None:
    """Cited {A,B,C,D}; top 20 holds A and C -> recall 2/4, hit; outside count passed through."""
    state = _state(candidates=_candidates("FIX0001", "FIX0002", "FIX0003"))
    m = measure_run(state, _case(["FIX0001", "FIX0003", "FIX0005", "FIX0007"], outside=3), "keyword", collection_by_id, 20, 30.0)
    assert (m.cited_found, m.cited_in_collection) == (2, 4)
    assert m.recall == pytest.approx(0.5)
    assert m.hit is True
    assert m.cited_outside_collection == 3
    assert m.minutes == pytest.approx(0.5)


def test_recall_counts_top_k_only_and_extra_search_separately(collection_by_id: dict) -> None:
    """A cited patent at rank 21 (Red Team extra search) is not in recall@20 but is counted apart."""
    ranked = [f"X{i}" for i in range(1, 21)] + ["FIX0001"]
    state = _state(candidates=_candidates(*ranked))
    m = measure_run(state, _case(["FIX0001"]), "patentscout", collection_by_id, 20, 1.0)
    assert m.recall == 0.0 and m.hit is False
    assert m.extra_search_found == 1


def test_keyword_system_has_no_quotes_blocker_or_report(collection_by_id: dict) -> None:
    """Measures that do not apply to keyword search are n/a (None), never invented."""
    m = measure_run(_state(candidates=_candidates("FIX0001")), _case(["FIX0001"]), "keyword", collection_by_id, 20, 1.0)
    assert (m.quote_accuracy, m.blocker_hit, m.citation_accuracy, m.extra_search_found) == (None, None, None, None)
    assert m.cost == 0.0


def test_quote_accuracy_rechecks_every_quote(collection_by_id: dict) -> None:
    """Two real quotes and one fake one flagged verified by mistake -> 2/3."""
    matches = [
        FeatureMatch(feature_id="F1", patent_id="FIX0001", verdict="covered", quote=REAL_QUOTE, quote_verified=True),
        FeatureMatch(feature_id="F2", patent_id="FIX0002", verdict="covered", quote="a silicon coating applied to a copper current collector", quote_verified=True),
        FeatureMatch(feature_id="F3", patent_id="FIX0003", verdict="partial", quote="an invented sentence", quote_verified=True),
        FeatureMatch(feature_id="F4", patent_id="FIX0004", verdict="not_covered"),
    ]
    m = measure_run(_state(matches=matches), _case(["FIX0001"]), "single_model", collection_by_id, 20, 1.0)
    assert (m.quotes_matching, m.quotes_total) == (2, 3)
    assert m.quote_accuracy == pytest.approx(2 / 3)


def test_blocker_hit_miss_and_none(collection_by_id: dict) -> None:
    """Named and cited is a hit; named and not cited is a miss; none named is a miss too."""
    case = _case(["FIX0001"])
    hit = measure_run(_state(red_team=RedTeamFinding(blocker_patent_id="FIX0001")), case, "patentscout", collection_by_id, 20, 1)
    miss = measure_run(_state(red_team=RedTeamFinding(blocker_patent_id="FIX0002")), case, "patentscout", collection_by_id, 20, 1)
    none = measure_run(_state(), case, "patentscout", collection_by_id, 20, 1)
    assert (hit.blocker_named, hit.blocker_hit) == (True, True)
    assert (miss.blocker_named, miss.blocker_hit) == (True, False)
    assert (none.blocker_named, none.blocker_hit) == (False, False)


def _report() -> Report:
    """One traced statement, one cited by number only, one with a wrong quote -> 1/3."""
    return Report(statements=[
        ReportStatement(text="a", citations=[Citation(patent_id="FIX0001", quote=REAL_QUOTE)]),
        ReportStatement(text="b", citations=[Citation(patent_id="FIX0001")]),
        ReportStatement(text="c", citations=[Citation(patent_id="FIX0001", quote="not in the claims")]),
    ])


def test_citation_accuracy_for_single_model(collection_by_id: dict) -> None:
    """Only statements traced to a verified quote count (Karan's checker)."""
    m = measure_run(_state(report=_report()), _case(["FIX0001"]), "single_model", collection_by_id, 20, 1)
    assert (m.statements_traced, m.statements_total) == (1, 3)
    assert m.citation_accuracy == pytest.approx(1 / 3)


def test_citation_accuracy_waits_for_the_real_report_writer(
    collection_by_id: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """n/a while the Report Writer is a stub; measured once it is not, with no harness change."""
    monkeypatch.setattr(report_writer, "__doc__", "Report Writer agent. STUB with the final signature.")
    assert is_stub(report_writer)
    state = _state(report=_report())
    assert measure_run(state, _case(["FIX0001"]), "patentscout", collection_by_id, 20, 1).citation_accuracy is None
    monkeypatch.setattr(report_writer, "__doc__", "Report Writer agent. Owner: Siddharth.")
    assert measure_run(state, _case(["FIX0001"]), "patentscout", collection_by_id, 20, 1).citation_accuracy == pytest.approx(1 / 3)


def test_cost_comes_from_usage_records(collection_by_id: dict) -> None:
    """Cost per run is the sum of the UsageRecords."""
    usage = [UsageRecord(agent="a", model="m", cost=0.25), UsageRecord(agent="b", model="m", cost=0.5)]
    m = measure_run(_state(usage=usage), _case(["FIX0001"]), "patentscout", collection_by_id, 20, 120.0)
    assert m.cost == pytest.approx(0.75) and m.minutes == pytest.approx(2.0)


def test_aggregate_mean_vs_pooled_recall(collection_by_id: dict) -> None:
    """Case 1 finds 1 of 1, case 2 finds 0 of 3: mean recall 50%, pooled 1/4, hit rate 50%."""
    one = measure_run(_state(candidates=_candidates("FIX0001")), _case(["FIX0001"]), "single_model", collection_by_id, 20, 60)
    two = measure_run(_state(candidates=_candidates("FIX0009")), _case(["FIX0002", "FIX0003", "FIX0004"]), "single_model", collection_by_id, 20, 180)
    agg = aggregate([one, two])
    assert agg.mean_recall == pytest.approx(0.5)
    assert agg.pooled_recall == pytest.approx(0.25)
    assert agg.hit_rate == pytest.approx(0.5)
    assert agg.mean_minutes == pytest.approx(2.0)
    assert agg.blocker_accuracy == 0.0 and agg.blocker_named == 0
    assert agg.quote_accuracy is None


def test_aggregate_of_keyword_runs_keeps_na(collection_by_id: dict) -> None:
    """Aggregating runs where a measure never applies keeps it n/a."""
    m = measure_run(_state(candidates=_candidates("FIX0001")), _case(["FIX0001"]), "keyword", collection_by_id, 20, 1)
    agg = aggregate([m, m])
    assert (agg.quote_accuracy, agg.blocker_accuracy, agg.citation_accuracy, agg.extra_search_found) == (None, None, None, None)
    assert agg.mean_recall == 1.0
