"""Memorization check (proposal 5.5): no tools, numbers parsed in code, budget and reuse."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from patentscout.config import Config
from patentscout.eval.memorization import extract_numbers, memorization_rate, run_memorization
from patentscout.eval.runner import Budget
from patentscout.llm import LLMClient, LLMError
from patentscout.testcase import TestCase

PRICED = Config(fake_llm=True, model_prices={"claude-haiku-5-5": {"input": 1.0, "output": 1.0}})


def _case(case_id: str = "C1") -> TestCase:
    """A case whose answer key is 10123456 and 9876543."""
    return TestCase(
        case_id=case_id, domain="medical", owner="Hamdan", patent_id="T1", filing_date=date(2022, 1, 1),
        title="t", abstract="a", plain_english_rewrite="An implant charged through the skin.",
        examiner_cited_ids_in_collection=["10123456", "9876543"],
    )


def _llm(answer: str, prompts: list[str]) -> LLMClient:
    """A fake model that always gives `answer`."""

    def respond(agent: str, system: str, user: str) -> str:
        prompts.append(system + user)
        return answer

    return LLMClient(PRICED, fake_responder=respond)


@pytest.mark.parametrize(
    "text, expected",
    [
        ('{"patent_numbers": ["US10,123,456B2", "9876543"]}', ["10123456", "9876543"]),
        ('{"patent_numbers": []}', []),
        ('Sure! {"patent_numbers": ["US 11000001 B1"]}', ["11000001"]),
        ("I recall US 10,123,456 and 7,654,321.", ["10123456", "7654321"]),
        ('{"patent_numbers": ["10123456", "10123456"]}', ["10123456"]),
    ],
)
def test_extract_numbers(text: str, expected: list[str]) -> None:
    """US prefix, commas, kind codes and duplicates are normalized; an empty list means none."""
    assert extract_numbers(text) == expected


def test_named_cited_patent_is_detected(tmp_path: Path) -> None:
    """Naming an examiner-cited patent counts; naming an unknown one does not."""
    prompts: list[str] = []
    llm = _llm('{"patent_numbers": ["US9,876,543", "55555555"]}', prompts)
    records = run_memorization([_case()], llm, {}, {"9876543"}, Budget(cap=1.0), tmp_path, phrasings=["rewrite"])
    record = records[0]
    assert record.named == ["9876543", "55555555"]
    assert record.named_cited == ["9876543"]
    assert record.named_in_collection == 1
    assert memorization_rate(records) == (1, 1)
    assert "no search tools" in prompts[0]
    assert "<<<UNTRUSTED source=invention text>>>" in prompts[0]


def test_claims_phrasing_needs_the_test_patent(tmp_path: Path) -> None:
    """No claims in the collection: the claims check is recorded as no_input."""
    records = run_memorization([_case()], _llm('{"patent_numbers": []}', []), {}, set(), Budget(cap=1.0), tmp_path)
    assert [r.status for r in records] == ["no_input", "done"]


def test_saved_answers_are_reused(tmp_path: Path) -> None:
    """A rerun does not ask the model again."""
    prompts: list[str] = []
    llm = _llm('{"patent_numbers": []}', prompts)
    run_memorization([_case()], llm, {}, set(), Budget(cap=1.0), tmp_path, phrasings=["rewrite"])
    run_memorization([_case()], llm, {}, set(), Budget(cap=1.0), tmp_path, phrasings=["rewrite"])
    assert len(prompts) == 1
    saved = json.loads((tmp_path / "memorization" / "C1__rewrite.json").read_text())
    assert saved["status"] == "done"


def test_budget_cap_stops_the_check(tmp_path: Path) -> None:
    """Calls cost money and stop at the cap like evaluation runs."""
    budget = Budget(cap=1e-9)
    records = run_memorization([_case("A"), _case("B")], _llm('{"patent_numbers": []}', []), {}, set(), budget, tmp_path, phrasings=["rewrite"])
    assert [r.status for r in records] == ["done", "skipped_budget"]
    assert budget.spent > 0


def test_model_failure_is_recorded(tmp_path: Path) -> None:
    """An LLMError is recorded and not counted as an answer."""

    def fail(agent: str, system: str, user: str) -> str:
        raise LLMError("down")

    records = run_memorization([_case()], LLMClient(PRICED, fake_responder=fail), {}, set(), Budget(cap=1.0), tmp_path, phrasings=["rewrite"])
    assert records[0].status == "failed"
    assert memorization_rate(records) == (0, 0)
