"""Single-model baseline: tools run in code, cutoff and numbers enforced, bounded loop."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Callable, Iterable

import pytest

from patentscout.baselines import single_model
from patentscout.config import Config
from patentscout.llm import LLMClient, LLMError
from patentscout.state import CaseState, PatentRecord
from patentscout.tools.retrieval import Retriever

CUTOFF = date(2021, 1, 1)
QUOTE = "a thermal cutoff circuit connected to a cell stack"
STATE = CaseState(case_id="S", invention_text="A pack that cuts power when a cell overheats.", cutoff_date=CUTOFF)


def _client(answers: Iterable[str]) -> tuple[LLMClient, list[str]]:
    """A fake model that gives the answers in order and records every prompt."""
    queue, prompts = iter(answers), []

    def respond(agent: str, system: str, user: str) -> str:
        prompts.append(user)
        return next(queue)

    return LLMClient(Config(fake_llm=True), fake_responder=respond), prompts


def _final(**overrides) -> str:
    """A complete final answer about FIX0001."""
    answer = {
        "action": "final",
        "features": [{"feature_id": "F1", "text": "thermal cutoff"}],
        "candidates": ["FIX0001", "FIX0003"],
        "matches": [{"feature_id": "F1", "patent_id": "FIX0001", "verdict": "covered", "quote": QUOTE, "claim_number": 1}],
        "blocker_patent_id": "FIX0001",
        "blocker_reasoning": "closest match",
        "report": [{"text": "F1 is close to FIX0001.", "citations": [{"patent_id": "FIX0001", "claim_number": 1, "quote": QUOTE}]}],
    }
    answer.update(overrides)
    return json.dumps(answer)


SEARCH = json.dumps({"action": "search", "query": "thermal cutoff battery cell"})


@pytest.fixture()
def run(fixture_retriever: Retriever, collection_by_id: dict[str, PatentRecord]) -> Callable:
    """Run the baseline on the fixture collection with scripted answers."""

    def go(answers: Iterable[str], config: Config = Config(fake_llm=True), state: CaseState = STATE):
        llm, prompts = _client(answers)
        result = single_model.run(state, llm=llm, retriever=fixture_retriever, collection=collection_by_id, config=config)
        return result, prompts

    return go


def test_normal_path_maps_answer_into_case_state(run: Callable) -> None:
    """Search, check a quote, answer: fields filled and every quote checked in code."""
    check = json.dumps({"action": "check_quote", "patent_id": "FIX0001", "quote": QUOTE})
    result, prompts = run([SEARCH, check, _final()])
    assert [c.patent_id for c in result.candidates] == ["FIX0001", "FIX0003"]
    assert [c.rank for c in result.candidates] == [1, 2]
    assert result.matches[0].quote_verified
    assert result.red_team.blocker_patent_id == "FIX0001"
    assert result.red_team.covers_all_features
    assert result.report.statements and result.report.limitations
    assert len(result.usage) == 3 and {u.agent for u in result.usage} == {"single_model"}
    assert result.errors == []
    assert "Found word for word in claim 1 of FIX0001" in prompts[2]


def test_invented_and_late_patents_are_dropped_and_recorded(run: Callable) -> None:
    """A number not in the collection (6.4) or filed after the cutoff (6.2) never reaches the output."""
    result, _ = run([SEARCH, _final(candidates=["US9999999", "FIX0012", "FIX0001"], blocker_patent_id="FIX0011")])
    assert [c.patent_id for c in result.candidates] == ["FIX0001"]
    assert result.red_team.blocker_patent_id is None
    messages = " ".join(e.message for e in result.errors)
    assert "US9999999 is not in the collection" in messages
    assert "FIX0012 was filed on or after the cutoff" in messages
    assert "FIX0011 was filed on or after the cutoff" in messages


def test_us_prefix_and_commas_are_accepted(run: Callable) -> None:
    """The chosen patent written with a US prefix is the same patent."""
    result, _ = run([SEARCH, _final(candidates=["usFIX0001"])])
    assert [c.patent_id for c in result.candidates] == ["FIX0001"]


def test_patent_named_without_search_is_flagged(run: Callable) -> None:
    """A valid number the model never retrieved is kept but recorded (memory use)."""
    result, _ = run([_final(candidates=["FIX0004"], matches=[], blocker_patent_id=None, report=[])])
    assert [c.patent_id for c in result.candidates] == ["FIX0004"]
    assert "named without being returned by a search" in result.errors[0].message


def test_unverified_quote_is_marked_unverified(run: Callable) -> None:
    """A made-up quote is kept for the measure but not verified."""
    fake = [{"feature_id": "F1", "patent_id": "FIX0001", "verdict": "covered", "quote": "a quantum flux battery"}]
    result, _ = run([SEARCH, _final(matches=fake)])
    assert not result.matches[0].quote_verified
    assert not result.red_team.covers_all_features


def test_tools_respect_the_cutoff(run: Callable) -> None:
    """Search never lists late patents, and reading a late patent's claims is refused."""
    read = json.dumps({"action": "read_claims", "patent_id": "FIX0012"})
    wide = json.dumps({"action": "search", "query": "fake implanted battery charging pad sodium cathode"})
    _, prompts = run([wide, read, _final()])
    assert "FIX0012" not in prompts[1].split("Step 1")[1].split("Result:")[1].split("Step 2")[0]
    assert "FIX0011" not in prompts[1]
    assert "Patent FIX0012 is not available in this search." in prompts[2]


def test_step_cap_forces_a_final_answer(run: Callable) -> None:
    """The loop stops at the configured cap; the last step demands the final answer."""
    config = Config(fake_llm=True, single_model_max_steps=3)
    result, prompts = run([SEARCH, SEARCH, _final()], config=config)
    assert len(prompts) == 3
    assert "This is your last action" in prompts[2]
    assert "This is your last action" not in prompts[1]
    assert result.candidates


def test_no_final_answer_within_cap_goes_to_review(run: Callable) -> None:
    """Still searching at the last step: retried once, then needs_review."""
    config = Config(fake_llm=True, single_model_max_steps=2)
    result, prompts = run([SEARCH, SEARCH, SEARCH], config=config)
    assert len(prompts) == 3
    assert result.status == "needs_review"
    assert "last action must be the final answer" in result.errors[0].message
    assert result.candidates == []


def test_invalid_output_retried_once_then_recorded(run: Callable) -> None:
    """Unparseable output gets one retry (D10), then an error and needs_review."""
    result, prompts = run(["not json", "still not json"])
    assert len(prompts) == 2 and "could not be used" in prompts[1]
    assert result.status == "needs_review"


def test_model_failure_is_recorded(fixture_retriever: Retriever, collection_by_id: dict) -> None:
    """An LLMError ends the run with an error instead of a crash."""

    def fail(agent: str, system: str, user: str) -> str:
        raise LLMError("provider down")

    llm = LLMClient(Config(fake_llm=True), fake_responder=fail)
    result = single_model.run(STATE, llm=llm, retriever=fixture_retriever, collection=collection_by_id, config=Config(fake_llm=True))
    assert result.status == "needs_review"
    assert "provider down" in result.errors[0].message


def test_missing_index_goes_to_review(tmp_path: Path) -> None:
    """No built index: needs_review with a clear error."""
    result = single_model.run(STATE, config=replace(Config(fake_llm=True), data_dir=tmp_path))
    assert result.status == "needs_review"
    assert "index" in result.errors[0].message.lower()


def test_invention_text_is_fenced(run: Callable) -> None:
    """The invention text reaches the model only inside the untrusted fence (6.7)."""
    _, prompts = run([_final()])
    assert "<<<UNTRUSTED source=invention text>>>" in prompts[0]
    assert STATE.invention_text in prompts[0]


@pytest.mark.parametrize(
    "text, kind",
    [
        ('{"action": "search", "query": "x"}', "_Search"),
        ('Sure: {"action": "read_claims", "patent_id": "1"}', "_ReadClaims"),
        ('{"action": "check_quote", "patent_id": "1", "quote": "q"}', "_CheckQuote"),
        ('{"action": "final"}', "_Final"),
    ],
)
def test_parse_action_accepts_each_action(text: str, kind: str) -> None:
    """Every action shape parses."""
    assert type(single_model.parse_action(text)).__name__ == kind


@pytest.mark.parametrize("text", ["no json", '{"action": "delete"}', '{"action": "search"}'])
def test_parse_action_rejects_bad_answers(text: str) -> None:
    """Unknown actions and missing fields are rejected."""
    with pytest.raises(ValueError):
        single_model.parse_action(text)


def test_answers_use_the_configured_output_limit(
    fixture_retriever: Retriever, collection_by_id: dict[str, PatentRecord], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every baseline call asks for the larger output limit, so a long final answer is not cut off."""
    llm, _ = _client([SEARCH, _final()])
    limits: list[int] = []
    real_complete = llm.complete

    def spy(agent: str, system: str, user: str, max_tokens: int = 2048):
        limits.append(max_tokens)
        return real_complete(agent, system, user, max_tokens)

    monkeypatch.setattr(llm, "complete", spy)
    config = Config(fake_llm=True, single_model_max_output_tokens=12345)
    single_model.run(STATE, llm=llm, retriever=fixture_retriever, collection=collection_by_id, config=config)
    assert limits == [12345, 12345]


def test_parse_action_takes_the_corrected_answer() -> None:
    """An answer followed by a corrected answer uses the correction, as Comparison does."""
    first = json.dumps({"action": "search", "query": "first try"})
    second = json.dumps({"action": "search", "query": "corrected"})
    action = single_model.parse_action(f"{first}\n\nWait, corrected answer:\n\n{second}")
    assert action.query == "corrected"


def test_parse_action_ignores_notes_with_braces() -> None:
    """A trailing note containing braces does not break a valid action."""
    action = single_model.parse_action(SEARCH + "\n\nNote: {not json}")
    assert action.query == "thermal cutoff battery cell"


def test_parse_action_rejects_cut_off_answer() -> None:
    """A final answer cut off mid-way is still invalid, never half-used."""
    with pytest.raises(ValueError):
        single_model.parse_action(_final()[:-40])
    with pytest.raises(ValueError, match="no JSON object"):
        single_model.parse_action("I will search next.")
