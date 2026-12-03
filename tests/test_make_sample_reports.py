"""Sample report script tests: picking runs, rendering, README. Offline, synthetic runs only."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import scripts.make_sample_reports as samples
from patentscout.config import Config
from patentscout.eval.runner import RunRecord, eval_dir, run_path
from patentscout.state import (
    LIMITATIONS_TEXT,
    Candidate,
    CaseError,
    CaseState,
    Citation,
    EarlyStop,
    Feature,
    FeatureMatch,
    RedTeamFinding,
    Report,
    ReportStatement,
)
from patentscout.testcase import TestCase

RUN_ID = "trial"


def case(case_id: str, domain: str, cited: list[str]) -> TestCase:
    """A minimal evaluation case."""
    return TestCase(
        case_id=case_id,
        domain=domain,
        owner="Test",
        patent_id=case_id,
        filing_date=date(2023, 1, 1),
        title=f"Title of {case_id}",
        abstract="An abstract.",
        plain_english_rewrite="A plain description.",
        examiner_cited_ids_in_collection=cited,
        examiner_cited_outside_count=0,
    )


def state(case_id: str, candidates: list[str], statements: int = 1, errors: int = 0, early: bool = False) -> CaseState:
    """A finished PatentAshikk state with the given candidates and report size."""
    quote = "a battery comprising a thermal cutoff"
    return CaseState(
        case_id=case_id,
        invention_text="A plain description.",
        cutoff_date=date(2023, 1, 1),
        features=[Feature(feature_id="F1", text="Thermal cutoff", search_terms=["cutoff"])],
        candidates=[
            Candidate(patent_id=p, rank=i, score=1.0 / i, method="combined")
            for i, p in enumerate(candidates, start=1)
        ],
        matches=[
            FeatureMatch(feature_id="F1", patent_id=candidates[0], verdict="covered",
                         quote=quote, claim_number=1, quote_verified=True)
        ],
        red_team=RedTeamFinding(blocker_patent_id=candidates[0], reasoning="Covers F1."),
        report=Report(
            statements=[
                ReportStatement(
                    text=f"Patent {candidates[0]} covers F1 (statement {n}).",
                    citations=[Citation(patent_id=candidates[0], claim_number=1, quote=quote)],
                )
                for n in range(statements)
            ],
            limitations=LIMITATIONS_TEXT,
        ),
        early_stop=EarlyStop(triggered=early, reason="vague" if early else ""),
        errors=[
            CaseError(agent="comparison", message=f"error {n}", timestamp="2026-11-23T20:00:00Z")
            for n in range(errors)
        ],
        status="awaiting_review",
    )


def save(config: Config, record: RunRecord) -> None:
    """Write one saved run where the evaluation puts it."""
    path = run_path(eval_dir(config, RUN_ID), record.case_id, record.phrasing, record.system)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.to_json(), encoding="utf-8")


def done(s: CaseState, phrasing: str = "rewrite") -> RunRecord:
    """A finished PatentAshikk run record."""
    return RunRecord(case_id=s.case_id, phrasing=phrasing, system="patentscout",
                     status="done", seconds=180.0, cost=0.04, state=s)


CASES = [
    case("C1", "chemistry", ["P1", "P2"]),
    case("C2", "chemistry", ["P3"]),
    case("E1", "electronics", ["P4"]),
    case("M1", "medical", ["P5"]),
]


def setup_runs(tmp_path: Path) -> Config:
    """Save runs: C1 and C2 each find one cited patent, C2 has more statements; E1 stopped early; M1 has no rewrite run."""
    config = Config(data_dir=tmp_path / "data")
    save(config, done(state("C1", ["X1", "P1"])))
    save(config, done(state("C2", ["P3", "X2"], statements=2)))
    save(config, done(state("C1", ["P1", "P2"]), phrasing="claims"))
    save(config, done(state("E1", ["P4"], statements=0, early=True)))
    save(config, done(state("M1", ["P5"]), phrasing="claims"))
    return config


def test_picks_best_run_per_domain_and_reports_missing_domains(tmp_path: Path) -> None:
    """One pick per domain from the rewrite runs; domains with no usable run are listed."""
    config = setup_runs(tmp_path)
    picks, problems = samples.pick_runs(
        CASES, eval_dir(config, RUN_ID), "rewrite", config.top_k
    )

    assert [(p.case.case_id, p.cited_found) for p in picks] == [("C2", 1)]
    assert any("electronics" in p for p in problems)
    assert any("medical" in p for p in problems)


def test_tie_breaks_on_errors_then_statements(tmp_path: Path) -> None:
    """With equal cited patents found, fewer errors wins, then more statements."""
    config = Config(data_dir=tmp_path / "data")
    save(config, done(state("C1", ["P1"], statements=1, errors=1)))
    save(config, done(state("C2", ["P3"], statements=1, errors=0)))
    picks, _ = samples.pick_runs(CASES[:2], eval_dir(config, RUN_ID), "rewrite", config.top_k)

    assert picks[0].case.case_id == "C2"


def test_cited_found_counts_only_the_top_k() -> None:
    """A cited patent ranked below top_k does not count."""
    s = state("C1", ["X1", "X2", "P1"])

    assert samples.cited_found(CASES[0], s, top_k=2) == 0
    assert samples.cited_found(CASES[0], s, top_k=3) == 1


def test_cases_chosen_by_hand_are_rendered_with_warnings(tmp_path: Path) -> None:
    """--cases renders exactly those runs and says when one is weak or missing."""
    config = setup_runs(tmp_path)
    picks, problems = samples.pick_runs(
        CASES, eval_dir(config, RUN_ID), "rewrite", config.top_k, ["E1", "M1", "NOPE"]
    )

    assert [p.case.case_id for p in picks] == ["E1"]
    assert any("E1" in p and "rendered anyway" in p for p in problems)
    assert any("M1" in p and "no finished" in p for p in problems)
    assert any("NOPE" in p for p in problems)


def test_writes_reports_and_readme_from_saved_runs_only(tmp_path: Path) -> None:
    """Each report has the label, the rendered report, the evidence and the fixed limitations."""
    config = setup_runs(tmp_path)
    out = tmp_path / "out"
    written, problems = samples.make_sample_reports(
        config, RUN_ID, out, "claims", cases=CASES
    )

    assert sorted(p.name for p in written) == ["C1.md", "M1.md", "README.md"]
    text = (out / "C1.md").read_text(encoding="utf-8")
    assert "unreviewed draft" in text
    assert "Examiner-cited patents found in the top results: 2 of 2" in text
    assert "# Novelty report: case C1" in text
    assert "Patent P1 covers F1 (statement 0). [1]" in text
    assert "## Evidence behind this report" in text
    assert "Quoted claim text" in text
    assert "**Likeliest blocker:** P1" in text
    assert LIMITATIONS_TEXT in text
    readme = (out / "README.md").read_text(encoding="utf-8")
    assert "| C1 | chemistry | [C1.md](C1.md) | best chemistry run;" in readme
    assert "electronics" in readme and "## Problems" in readme


def test_recorded_errors_are_shown(tmp_path: Path) -> None:
    """Errors on the run are listed so the sample does not hide problems."""
    config = Config(data_dir=tmp_path / "data")
    save(config, done(state("C1", ["P1"], errors=1)))
    out = tmp_path / "out"
    samples.make_sample_reports(config, RUN_ID, out, cases=CASES[:1])

    assert "### Recorded errors" in (out / "C1.md").read_text(encoding="utf-8")


def test_missing_run_id_writes_nothing(tmp_path: Path) -> None:
    """A run id with no saved runs is reported, not raised, and no folder is filled."""
    written, problems = samples.make_sample_reports(
        Config(data_dir=tmp_path / "data"), "missing", tmp_path / "out", cases=CASES
    )

    assert written == []
    assert problems and "no saved patentscout runs" in problems[0]
    assert not (tmp_path / "out").exists()
