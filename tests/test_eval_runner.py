"""Evaluation runner: phrasings, saving and reuse, budget stop, failures, end to end."""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path

import pytest

from patentscout.baselines import single_model
from patentscout.config import Config
from patentscout.eval import cases as eval_cases
from patentscout.eval.__main__ import config_snapshot
from patentscout.eval.report import score_runs, write_report
from patentscout.eval.runner import Budget, BudgetNotSetError, run_evaluation, spent_so_far
from patentscout.eval.systems import run_patentscout
from patentscout.baselines import keyword
from patentscout.llm import LLMClient
from patentscout.state import CaseState, PatentRecord, UsageRecord
from patentscout.testcase import TestCase
from patentscout.tools.retrieval import Retriever

REWRITE = (
    "Our charger watches the battery voltage while it charges. As the voltage gets close to the limit, "
    "the controller slowly lowers the charging current. During charging it also evens out the charge "
    "between the cells connected in series."
)


def _case(case_id: str = "FIX0010", domain: str = "electronics") -> TestCase:
    """A case whose test patent (FIX0010, filed 2020-06-01) is in the fixture collection."""
    return TestCase(
        case_id=case_id, domain=domain, owner="Albarrak", patent_id="FIX0010", filing_date=date(2020, 6, 1),
        title="Fake fast-charge preheater", abstract="abstract", plain_english_rewrite=REWRITE,
        examiner_cited_ids_in_collection=["FIX0006", "FIX0007"], examiner_cited_outside_count=1,
    )


class Counting:
    """A fake system that records its inputs and costs a fixed amount per run."""

    def __init__(self, cost: float = 0.0, fail: bool = False) -> None:
        self.cost, self.fail, self.seen = cost, fail, []

    def __call__(self, state: CaseState) -> CaseState:
        self.seen.append(state)
        if self.fail:
            raise RuntimeError("system broke")
        return state.model_copy(update={"usage": [UsageRecord(agent="x", model="m", cost=self.cost)]})


def test_each_case_runs_twice_with_cutoff_and_claims(tmp_path: Path, collection_by_id: dict) -> None:
    """Claims phrasing is every claim from the collection; rewrite is the rewrite; cutoff = filing date."""
    system = Counting()
    records = run_evaluation([_case()], {"s": system}, collection_by_id, Budget(cap=1.0), tmp_path)
    assert [r.phrasing for r in records] == ["claims", "rewrite"]
    claims_state, rewrite_state = system.seen
    assert claims_state.invention_text.startswith("1. A fake preheater configured to warm")
    assert rewrite_state.invention_text == REWRITE
    assert claims_state.cutoff_date == date(2020, 6, 1)
    assert claims_state.case_id == "FIX0010__claims"


def test_saved_runs_are_reused_and_failures_retried(tmp_path: Path, collection_by_id: dict) -> None:
    """A rerun reuses finished runs, and retries a run that failed."""
    good, bad = Counting(), Counting(fail=True)
    first = run_evaluation([_case()], {"good": good, "bad": bad}, collection_by_id, Budget(cap=1.0), tmp_path)
    assert [r.status for r in first] == ["done", "failed", "done", "failed"]
    assert "system broke" in first[1].error
    bad.fail = False
    second = run_evaluation([_case()], {"good": good, "bad": bad}, collection_by_id, Budget(cap=1.0), tmp_path)
    assert len(good.seen) == 2, "finished runs must not run again"
    assert len(bad.seen) == 4
    assert all(r.status == "done" for r in second)
    assert (tmp_path / "runs" / "good" / "FIX0010__claims.json").exists()


def test_budget_cap_stops_new_runs(tmp_path: Path, collection_by_id: dict) -> None:
    """Cap 2.5 at $1 a run: three runs start, then every later run is skipped (D16)."""
    system = Counting(cost=1.0)
    cases = [_case("A"), _case("B")]
    budget = Budget(cap=2.5)
    records = run_evaluation(cases, {"s": system}, collection_by_id, budget, tmp_path)
    assert [r.status for r in records] == ["done", "done", "done", "skipped_budget"]
    assert budget.spent == pytest.approx(3.0)
    assert len(system.seen) == 3


def test_budget_counts_money_already_spent_on_resume(tmp_path: Path, collection_by_id: dict) -> None:
    """Resuming a run id starts from what its saved runs already cost."""
    run_evaluation([_case("A")], {"s": Counting(cost=1.0)}, collection_by_id, Budget(cap=5.0), tmp_path)
    assert spent_so_far(tmp_path) == pytest.approx(2.0)
    late = Counting(cost=1.0)
    records = run_evaluation([_case("B")], {"s": late}, collection_by_id, Budget(cap=2.0, spent=spent_so_far(tmp_path)), tmp_path)
    assert [r.status for r in records] == ["skipped_budget", "skipped_budget"]
    assert late.seen == []


def test_no_budget_cap_refuses_to_start(tmp_path: Path, collection_by_id: dict) -> None:
    """A cap of 0 means D16 is not set yet: nothing runs."""
    with pytest.raises(BudgetNotSetError):
        run_evaluation([_case()], {"s": Counting()}, collection_by_id, Budget(cap=0.0), tmp_path)


def test_missing_test_patent_skips_only_the_claims_run(tmp_path: Path) -> None:
    """Without the test patent in the collection there is no claim text; the rewrite still runs."""
    records = run_evaluation([_case()], {"s": Counting()}, {}, Budget(cap=1.0), tmp_path)
    assert [r.status for r in records] == ["no_input", "done"]


def test_challenge_cases_are_not_evaluation_cases() -> None:
    """Karan's challenge cases stay out of the 30-case evaluation."""
    loaded = eval_cases.load_eval_cases()
    assert loaded and all(c.domain in ("chemistry", "electronics", "medical") for c in loaded)
    challenge = sorted(Path(eval_cases.TESTCASES_DIR, "challenge").glob("*.json"))
    assert eval_cases.load_eval_cases(challenge) == []


def test_config_snapshot_never_contains_the_api_key() -> None:
    """The run record keeps every setting except the key."""
    snapshot = config_snapshot(Config(anthropic_api_key="secret-key"))
    assert "anthropic_api_key" not in snapshot
    assert "secret-key" not in json.dumps(snapshot)
    assert snapshot["top_k"] == 20


@pytest.mark.usefixtures("fake_feature_parser", "fake_search", "fake_comparison", "fake_red_team")
def test_three_real_systems_end_to_end(
    tmp_path: Path, collection: list[PatentRecord], collection_by_id: dict, fixture_retriever: Retriever
) -> None:
    """Keyword, single model and PatentAshikk on one fixture case, scored and reported."""
    config = Config(fake_llm=True, budget_cap_usd=1.0)

    def single(agent: str, system: str, user: str) -> str:
        return json.dumps({"action": "final", "features": [{"feature_id": "F1", "text": "taper"}],
                           "candidates": ["FIX0006"], "matches": [], "blocker_patent_id": "FIX0006", "report": []})

    llm = LLMClient(config, fake_responder=single)
    systems = {
        "keyword": lambda s: keyword.run(s, retriever=fixture_retriever, config=config),
        "single_model": lambda s: single_model.run(s, llm=llm, retriever=fixture_retriever, collection=collection_by_id, config=config),
        "patentscout": lambda s: run_patentscout(s, fixture_retriever),
    }
    case = _case()
    records = run_evaluation([case], systems, collection_by_id, Budget(cap=1.0), tmp_path / "eval")
    assert [r.status for r in records] == ["done"] * 6, [r.error for r in records]
    for record in records:
        assert "FIX0010" not in {c.patent_id for c in record.state.candidates}, "the test patent must never find itself"

    scored = score_runs(records, {case.case_id: case}, lambda ids: {i: collection_by_id[i] for i in ids if i in collection_by_id}, 20)
    summary = write_report(tmp_path / "results", {"run_id": "t", "git_commit": "abc"}, scored, [], [], tmp_path / "sheets", None, config)
    text = summary.read_text()
    for heading in ("## All cases", "## Per domain", "## Recall@20 per case", "## Cited patents outside the collection",
                    "## Memorization check", "## Rewrite overlap with claims", "## Hand-checked measures"):
        assert heading in text
    rows = list(csv.DictReader(open(tmp_path / "results" / "per_case.csv")))
    assert len(rows) == 6
    keyword_row = next(r for r in rows if r["system"] == "keyword")
    assert keyword_row["quote_accuracy"] == "n/a" and keyword_row["blocker_hit"] == "n/a"
    single_row = next(r for r in rows if r["system"] == "single_model" and r["phrasing"] == "rewrite")
    assert single_row["recall"] == "0.5" and single_row["blocker_hit"] == "True"
    patentscout_row = next(r for r in rows if r["system"] == "patentscout")
    assert patentscout_row["citation_accuracy"] == "n/a", "Report Writer is still a stub"


def test_command_line_run_and_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, collection: list[PatentRecord]
) -> None:
    """`run` then `report` on a fixture DATA_DIR: results written, sheets exported, no key saved."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    import patentscout.eval.__main__ as cli
    from patentscout.tools.retrieval import SearchIndex
    from tests.conftest import fake_embedder

    data = tmp_path / "data"
    data.mkdir()
    pq.write_table(pa.Table.from_pylist([p.model_dump() for p in collection]), data / "collection.parquet")
    SearchIndex.build(collection, fake_embedder, Config().embedding_model).save(data / "index")
    case_file = tmp_path / "FIX0010.json"
    case_file.write_text(_case().model_dump_json(), encoding="utf-8")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-key")
    monkeypatch.setenv("PATENTSCOUT_BUDGET_CAP_USD", "1")
    monkeypatch.setattr(cli, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(cli, "RATINGS_FILE", tmp_path / "results" / "usefulness_ratings.csv")

    def systems(config: Config, retriever: Retriever) -> dict:
        """Fake systems: PatentAshikk returns ranked candidates and one match."""
        def patentscout(state: CaseState) -> CaseState:
            return keyword.run(state, retriever=retriever, config=config)
        return {"keyword": patentscout, "patentscout": patentscout}

    monkeypatch.setattr(cli, "default_systems", systems)
    monkeypatch.setattr(cli, "LLMClient", lambda config: LLMClient(Config(fake_llm=True), fake_responder=lambda a, s, u: '{"patent_numbers": ["FIX0006"]}'))

    assert cli.main(["run", "--run-id", "t1", "--cases", str(case_file), "--systems", "keyword", "patentscout"]) == 0
    results = tmp_path / "results" / "t1"
    assert {p.name for p in results.iterdir()} == {"summary.md", "per_case.csv", "per_domain.csv", "memorization.csv", "overlap.csv", "run_info.json"}
    info = (results / "run_info.json").read_text()
    assert "secret-key" not in info and '"git_commit"' in info
    summary = (results / "summary.md").read_text()
    assert "None of the 1 rewrites is above" in summary
    assert (data / "eval_runs" / "t1" / "sheets" / "valid_misses_Albarrak.csv").exists()

    assert cli.main(["report", "--run-id", "t1", "--cases", str(case_file)]) == 0
    assert (results / "summary.md").read_text() == summary


def test_command_line_refuses_without_budget_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With no cap set (D16), `run` stops before any model call."""
    import patentscout.eval.__main__ as cli

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("PATENTSCOUT_BUDGET_CAP_USD", "0")
    monkeypatch.setattr(cli.Retriever, "load", classmethod(lambda cls, config: None))
    monkeypatch.setattr(cli, "load_patents", lambda config, ids: {})
    monkeypatch.setattr(cli, "default_systems", lambda config, retriever: {"s": Counting()})
    assert cli.main(["run", "--run-id", "t2", "--systems", "keyword"]) == 1


def test_summary_lists_finished_runs_with_recorded_errors(tmp_path: Path, collection_by_id: dict) -> None:
    """A run scored as done but with a recorded error (e.g. no final answer) is listed, not hidden."""
    from datetime import datetime, timezone

    from patentscout.state import CaseError

    def no_answer(state: CaseState) -> CaseState:
        error = CaseError(agent="single_model", message="Invalid model output after retry: not a valid action",
                          timestamp=datetime.now(timezone.utc))
        return state.model_copy(update={"errors": [error], "status": "needs_review"})

    case = _case()
    records = run_evaluation([case], {"single_model": no_answer}, collection_by_id, Budget(cap=1.0), tmp_path / "eval",
                             ["rewrite"])
    assert [r.status for r in records] == ["done"]
    scored = score_runs(records, {case.case_id: case}, lambda ids: {}, 20)
    text = write_report(tmp_path / "results", {"run_id": "t"}, scored, [], [], tmp_path / "sheets", None,
                        Config(fake_llm=True)).read_text()
    section = text.split("## Runs that finished with recorded errors")[1]
    assert "FIX0010 / rewrite / single_model: status needs_review; 1 error(s) (single_model 1)" in section
    assert "not a valid action" in section


def test_summary_shows_challenge_cases_or_how_to_run_them(tmp_path: Path, collection_by_id: dict) -> None:
    """The saved challenge-case output appears in the summary; without it, the section says n/a and how to run it."""
    from patentscout.eval.report import CHALLENGE_FILE, read_challenge

    case = _case()
    records = run_evaluation([case], {"s": Counting()}, collection_by_id, Budget(cap=1.0), tmp_path / "eval", ["rewrite"])
    scored = score_runs(records, {case.case_id: case}, lambda ids: {}, 20)
    config = Config(fake_llm=True)

    assert read_challenge(tmp_path / "eval") is None
    text = write_report(tmp_path / "r1", {"run_id": "t"}, scored, [], [], tmp_path / "s", None, config).read_text()
    assert "## Challenge cases" in text and "n/a, not run for this run id" in text

    (tmp_path / "eval" / CHALLENGE_FILE).write_text("PASS  CHAL-VAGUE-1  (vague)\n\n0 of 1 challenge case(s) failed\n")
    challenge = read_challenge(tmp_path / "eval")
    text = write_report(tmp_path / "r2", {"run_id": "t"}, scored, [], [], tmp_path / "s", None, config, challenge).read_text()
    section = text.split("## Challenge cases")[1].split("## Failed")[0]
    assert "PASS  CHAL-VAGUE-1  (vague)" in section and "0 of 1 challenge case(s) failed" in section
