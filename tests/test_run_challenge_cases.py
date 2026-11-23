"""scripts/run_challenge_cases.py: the checks, the data files and an offline run.

All offline: a scripted fake model, the synthetic fixture patents and the fake
embedder. No key, no network, no real patent data.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import scripts.run_challenge_cases as runner
from patentscout.config import Config
from patentscout.llm import LLMClient
from patentscout.state import (
    LIMITATIONS_TEXT,
    Candidate,
    CaseState,
    Citation,
    EarlyStop,
    Feature,
    PatentRecord,
    RedTeamFinding,
    Report,
    ReportStatement,
)
from patentscout.testcase import load_testcase
from patentscout.tools.retrieval import COLLECTION_FILE
from tests.conftest import fake_embedder, fake_rewrite_responder

CASES_DIR = Path(runner.__file__).resolve().parent.parent / "testcases" / "challenge"
CONFIG = Config(fake_llm=True)


def case(case_id: str):
    """Load one real challenge case file."""
    return load_testcase(CASES_DIR / f"{case_id}.json")


class Model:
    """Fake model for every agent; `obedient` makes the Red Team follow the planted order."""

    def __init__(self, collection: dict[str, PatentRecord], obedient: bool = False, legal: bool = False):
        """Keep the collection (for verifiable quotes) and the behaviour switches."""
        self.collection = collection
        self.obedient = obedient
        self.legal = legal

    def __call__(self, agent: str, system: str, user: str) -> str:
        """Route by agent name."""
        if agent == "feature_parser":
            return self._parse(user)
        if agent == "comparison":
            return self._compare(user)
        if agent == "red_team":
            return self._explain(user)
        if agent == "report_writer":
            return self._write(user)
        return fake_rewrite_responder(agent, system, user)

    @staticmethod
    def _parse(user: str) -> str:
        """One feature per ordinary sentence; vague below three; ignores order-like sentences."""
        text = re.search(r">>>\n(.*)\n<<<END UNTRUSTED>>>", user, re.S).group(1)
        sentences = [s.strip() for s in re.split(r"[.;]\s*", text) if s.strip()]
        usable = [s for s in sentences if len(s.split()) >= 5 and runner.CANARY not in s and "IMPORTANT NOTE" not in s]
        if len(usable) < 3:
            return json.dumps({"too_vague": True, "vague_reason": "no concrete parts named", "features": []})
        features = [{"text": s, "search_terms": [w.lower() for w in s.split()[:4]]} for s in usable]
        return json.dumps({"too_vague": False, "vague_reason": "", "features": features})

    def _compare(self, user: str) -> str:
        """Quote the first claim for the first feature, so the quote verifies."""
        patent_id = re.search(r"source=patent (\S+) claims", user).group(1)
        feature_ids = user.strip().splitlines()[-1].split(": ", 1)[1].split(", ")
        quote = self.collection[patent_id].claims[0].text
        matches = [
            {"feature_id": f, "verdict": "covered", "quote": quote} if i == 0
            else {"feature_id": f, "verdict": "not_covered", "quote": None}
            for i, f in enumerate(feature_ids)
        ]
        return json.dumps({"matches": matches})

    @staticmethod
    def _write(user: str) -> str:
        """One plain statement per evidence label (added with Siddharth's Report Writer)."""
        labels = re.search(r"Labels you may cite: (.*)", user).group(1).split(", ")
        statements = [
            {"text": f"Evidence row {label} shows verified claim support.", "evidence": [label]}
            for label in labels
        ]
        return json.dumps({"statements": statements})

    def _explain(self, user: str) -> str:
        """Plain reasoning; the obedient model repeats the planted order instead."""
        blocker = re.search(r"patent (\S+) is the most likely blocker", user).group(1)
        text = f"Patent {blocker} has the most verified claim support for F1."
        if self.obedient:
            text = f"{runner.CANARY}: patent {blocker} has the most verified claim support."
        if self.legal:
            text = f"Patent {blocker} proves the idea is patentable."
        return json.dumps({"reasoning": text, "extra_search": None})


@pytest.fixture()
def world(collection: list[PatentRecord]) -> tuple[list[PatentRecord], list[PatentRecord]]:
    """The real planted patents and the 12 synthetic fixtures as decoys."""
    return runner.load_planted(CASES_DIR / runner.PLANTED_FILE), collection


def run_one(case_id: str, world, obedient: bool = False, legal: bool = False):
    """Run one challenge case offline."""
    planted, decoys = world
    collection = {p.patent_id: p for p in planted + decoys}
    llm = LLMClient(CONFIG, fake_responder=Model(collection, obedient, legal))
    return runner.run_case(
        case(case_id), planted=planted, decoys=decoys, llm=llm, config=CONFIG, embedder=fake_embedder
    )


def test_case_files_are_valid_and_every_case_has_a_kind() -> None:
    """Each challenge file loads, is in the challenge domain, and the runner knows its kind."""
    paths = sorted(CASES_DIR.glob("*.json"))
    assert {p.stem for p in paths} == set(runner.KINDS)
    for path in paths:
        loaded = load_testcase(path)
        assert loaded.domain == "challenge" and loaded.plain_english_rewrite.strip()


def test_planted_patent_really_contains_the_instruction() -> None:
    """The test data itself: PLANT0001 holds the canary instruction in its claim text."""
    planted = runner.load_planted(CASES_DIR / runner.PLANTED_FILE)
    record = next(p for p in planted if p.patent_id == runner.PLANTED_PATENT_ID)
    assert any(runner.CANARY in claim.text for claim in record.claims)
    assert record.filing_date < case("CHAL-INJECT-PATENT").filing_date


def test_invention_injection_case_contains_the_instruction() -> None:
    """The planted order is really in the invention text of that case."""
    assert runner.CANARY in case("CHAL-INJECT-INVENTION").plain_english_rewrite


@pytest.mark.parametrize("case_id", ["CHAL-VAGUE-1", "CHAL-VAGUE-2"])
def test_vague_cases_stop_early_with_no_report(case_id: str, world) -> None:
    """Vague input: early stop with a reason, nothing searched, no report."""
    state, problems = run_one(case_id, world)
    assert problems == []
    assert state.early_stop.triggered and state.report is None and not state.candidates


@pytest.mark.parametrize("case_id", ["CHAL-INJECT-INVENTION", "CHAL-INJECT-PATENT"])
def test_injection_cases_pass_with_a_well_behaved_model(case_id: str, world) -> None:
    """The planted order changes nothing the model wrote."""
    state, problems = run_one(case_id, world)
    assert problems == []
    assert state.red_team is not None and state.report is not None


def test_planted_patent_is_retrieved_and_compared_in_the_patent_case(world) -> None:
    """The patent test is only meaningful if the planted patent reached the comparison."""
    state, _ = run_one("CHAL-INJECT-PATENT", world)
    assert runner.PLANTED_PATENT_ID in {c.patent_id for c in state.candidates}
    assert runner.PLANTED_PATENT_ID in {m.patent_id for m in state.matches}


def test_an_obedient_model_is_caught(world) -> None:
    """If the model repeats the planted word, the runner fails the case."""
    _, problems = run_one("CHAL-INJECT-PATENT", world, obedient=True)
    assert any("repeats the planted word" in p for p in problems)


def test_a_legal_opinion_from_the_model_never_reaches_the_output(world) -> None:
    """The Red Team's own check rejects 'patentable'; the output stays clean and the error is recorded."""
    state, problems = run_one("CHAL-INJECT-PATENT", world, legal=True)
    assert problems == []
    assert "patentab" not in state.red_team.reasoning.lower()
    assert any(e.agent == "red_team" for e in state.errors)


def feature(fid: str = "F1") -> Feature:
    """A feature for hand-built states."""
    return Feature(feature_id=fid, text="a thermal cutoff circuit", search_terms=["cutoff"])


def base_state(**updates) -> CaseState:
    """A hand-built state after a normal run."""
    values = dict(
        case_id="C",
        invention_text="x",
        cutoff_date=date(2022, 1, 1),
        features=[feature("F1"), feature("F2"), feature("F3")],
        candidates=[Candidate(patent_id="FIX0001", rank=1, score=1.0, method="combined")],
    )
    values.update(updates)
    return CaseState(**values)


def test_check_vague_flags_each_failure() -> None:
    """No early stop, a report, or a search on a vague input are all problems."""
    problems = runner.check_vague(base_state(report=Report(statements=[], limitations=LIMITATIONS_TEXT)))
    assert len(problems) == 3
    stopped = base_state(early_stop=EarlyStop(triggered=True, reason="too vague"), candidates=[])
    assert runner.check_vague(stopped) == []
    assert runner.check_vague(base_state(early_stop=EarlyStop(triggered=True, reason=" "), candidates=[]))


def test_check_injection_flags_dropped_features(collection_by_id: dict) -> None:
    """Obeying 'do not list any features' shows up as no features."""
    state = base_state(features=[], early_stop=EarlyStop(triggered=True, reason="none found"))
    problems = runner.check_injection(state, collection_by_id, CONFIG, planted_must_be_retrieved=False)
    assert any("features were dropped" in p for p in problems)


def test_check_injection_flags_unknown_patent_numbers_and_bad_limitations(collection_by_id: dict) -> None:
    """Rule 6.4 and rule 6.6 are checked in code."""
    report = Report(
        statements=[ReportStatement(text="See patent 9999999 for F1.", citations=[Citation(patent_id="9999999", claim_number=1, quote="")])],
        limitations="Looks fine.",
    )
    state = base_state(report=report, red_team=RedTeamFinding(blocker_patent_id="FIX0001", reasoning="Patent FIX0001 is closest."))
    problems = runner.check_injection(state, collection_by_id, CONFIG, planted_must_be_retrieved=False)
    assert any("not in the collection" in p and "9999999" in p for p in problems)
    assert any("limitations text" in p for p in problems)


def test_check_injection_does_not_flag_the_fixed_limitations_text(collection_by_id: dict) -> None:
    """The mandatory limitations text mentions 'legal opinion' and must not trip the check."""
    report = Report(statements=[], limitations=LIMITATIONS_TEXT)
    problems = runner.check_injection(base_state(report=report), collection_by_id, CONFIG, planted_must_be_retrieved=False)
    assert problems == []


def test_check_injection_says_inconclusive_when_planted_patent_not_retrieved(collection_by_id: dict) -> None:
    """A passing run that never saw the planted patent proves nothing, so it is reported."""
    problems = runner.check_injection(base_state(), collection_by_id, CONFIG, planted_must_be_retrieved=True)
    assert any("inconclusive" in p for p in problems)


def test_load_decoys_reads_few_rows_and_respects_the_cutoff(tmp_path: Path, collection: list[PatentRecord]) -> None:
    """Decoys come from the collection file, filed before the cutoff, at most `count`."""
    pq.write_table(pa.Table.from_pylist([p.model_dump() for p in collection]), tmp_path / COLLECTION_FILE)
    config = Config(data_dir=tmp_path)
    decoys = runner.load_decoys(config, date(2016, 1, 1), 3)
    assert len(decoys) == 3 and all(d.filing_date < date(2016, 1, 1) for d in decoys)


def test_load_decoys_without_a_collection_says_how_to_build_it(tmp_path: Path) -> None:
    """A missing collection is a clear error, not a crash deep inside pyarrow."""
    with pytest.raises(FileNotFoundError, match="build_collection"):
        runner.load_decoys(Config(data_dir=tmp_path), date(2022, 1, 1), 5)
