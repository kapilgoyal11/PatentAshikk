"""Search agent tests: self-check, rewrite loop, retry limit, failures, rule 6.2."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Callable

import numpy as np
import pytest

from patentscout.agents import search
from patentscout.config import Config
from patentscout.llm import LLMClient, LLMError
from patentscout.state import Candidate, CaseState, Feature
from patentscout.tools.retrieval import Retriever
from tests.conftest import fake_rewrite_responder

CUTOFF = date(2021, 1, 1)


class ScriptedRetriever:
    """Returns a fixed ranked id list per query; records every query it gets."""

    def __init__(self, results: dict[str, list[str]]) -> None:
        self.results = results
        self.queries: list[str] = []

    def combined_search(self, query: str, cutoff_date: date, top_k: int) -> list[Candidate]:
        """Return the scripted ids for this query as ranked candidates."""
        self.queries.append(query)
        ids = self.results.get(query, [])[:top_k]
        return [
            Candidate(patent_id=pid, rank=i, score=1.0 / i, method="combined")
            for i, pid in enumerate(ids, start=1)
        ]


def _state(*terms: str) -> CaseState:
    """A case whose features F1.. have the given one-word search terms."""
    features = [
        Feature(feature_id=f"F{i}", text=f"feature about {term}", search_terms=[term])
        for i, term in enumerate(terms, start=1)
    ]
    return CaseState(
        case_id="S1", invention_text="text", cutoff_date=CUTOFF, features=features
    )


def _llm(responder: Callable[[str, str, str], str]) -> tuple[LLMClient, list[str]]:
    """A fake-mode client that records every user prompt it receives."""
    prompts: list[str] = []

    def recording(agent: str, system: str, user: str) -> str:
        prompts.append(user)
        return responder(agent, system, user)

    return LLMClient(Config(fake_llm=True), fake_responder=recording), prompts


def _rewrite_to(query: str) -> Callable[[str, str, str], str]:
    """A responder that rewrites every requested feature to `query`."""

    def responder(agent: str, system: str, user: str) -> str:
        ids = user.strip().splitlines()[-1].split(": ", 1)[1].split(", ")
        return json.dumps({"queries": [{"feature_id": f, "query": query} for f in ids]})

    return responder


# Every feature keeps its best result in the top k, so a feature is uncovered
# only when its own search finds nothing: gamma finds nothing, F3 starts uncovered.
CROWDED = {"alpha": ["A", "B"], "beta": ["A", "B"], "gamma": []}
SMALL = replace(Config(), top_k=2)


def test_all_features_covered_needs_no_rewrite() -> None:
    """When every feature has a candidate, one pass and no model call."""
    retriever = ScriptedRetriever({"alpha": ["A"], "beta": ["B"]})
    llm, prompts = _llm(_rewrite_to("unused"))
    result = search.run(_state("alpha", "beta"), llm=llm, retriever=retriever, config=SMALL)
    assert [c.patent_id for c in result.candidates] == ["A", "B"]
    assert result.candidates[0].matched_feature_ids == ["F1"]
    assert len(result.search_attempts) == 1
    assert result.search_attempts[0].features_uncovered == []
    assert prompts == []
    assert not result.early_stop.triggered


def test_self_check_triggers_rewrite_of_weak_feature_only() -> None:
    """An uncovered feature is rewritten and re-searched; covered ones are not."""
    retriever = ScriptedRetriever({**CROWDED, "gamma rewritten": ["A", "C"]})
    llm, prompts = _llm(_rewrite_to("gamma rewritten"))
    result = search.run(
        _state("alpha", "beta", "gamma"), llm=llm, retriever=retriever, config=SMALL
    )
    first, second = result.search_attempts
    assert first.features_uncovered == ["F3"]
    assert second.queries == ["F3: gamma rewritten"]
    assert second.features_uncovered == []
    assert len(prompts) == 1 and "F3" in prompts[0] and "F1:" not in prompts[0]
    assert retriever.queries == ["text", "alpha", "beta", "gamma", "gamma rewritten"]
    assert "F3" in result.candidates[0].matched_feature_ids
    assert not result.early_stop.triggered
    assert [u.agent for u in result.usage] == ["search"]


def test_retry_limit_holds_then_early_stop() -> None:
    """A feature that never gets candidates is retried exactly twice (D10), then D11b."""
    retriever = ScriptedRetriever(CROWDED)
    llm, prompts = _llm(_rewrite_to("still nothing"))
    result = search.run(
        _state("alpha", "beta", "gamma"), llm=llm, retriever=retriever, config=SMALL
    )
    assert SMALL.search_max_retries == 2
    assert len(result.search_attempts) == 3
    assert len(prompts) == 2
    assert retriever.queries.count("still nothing") == 2
    assert result.early_stop.triggered
    assert "F3" in result.early_stop.reason and "D11b" in result.early_stop.reason
    assert result.candidates, "candidates are kept for the reviewer"
    assert result.status == "in_progress"


def test_retry_limit_comes_from_config() -> None:
    """With zero retries configured, no rewrite is ever asked for."""
    llm, prompts = _llm(_rewrite_to("unused"))
    result = search.run(
        _state("alpha", "beta", "gamma"),
        llm=llm,
        retriever=ScriptedRetriever(CROWDED),
        config=replace(SMALL, search_max_retries=0),
    )
    assert len(result.search_attempts) == 1
    assert prompts == []
    assert result.early_stop.triggered


def test_invalid_rewrite_output_retried_once_then_recorded() -> None:
    """Unusable model output is retried once (D10), then recorded as an error."""
    llm, prompts = _llm(lambda a, s, u: "not json at all")
    result = search.run(
        _state("alpha", "beta", "gamma"),
        llm=llm,
        retriever=ScriptedRetriever(CROWDED),
        config=SMALL,
    )
    assert len(prompts) == 2
    assert "could not be used" in prompts[1]
    assert len(result.errors) == 1 and result.errors[0].agent == "search"
    assert len(result.search_attempts) == 1
    assert result.early_stop.triggered
    assert len(result.usage) == 2


def test_invalid_then_valid_output_recovers() -> None:
    """A bad first answer followed by a good one continues the search."""
    answers = iter(["oops", json.dumps({"queries": [{"feature_id": "F3", "query": "gamma rewritten"}]})])
    llm, _ = _llm(lambda a, s, u: next(answers))
    result = search.run(
        _state("alpha", "beta", "gamma"),
        llm=llm,
        retriever=ScriptedRetriever({**CROWDED, "gamma rewritten": ["A", "C"]}),
        config=SMALL,
    )
    assert result.errors == []
    assert not result.early_stop.triggered


def test_model_call_failure_is_recorded_not_raised() -> None:
    """An LLMError during a rewrite is recorded on the case; search keeps its results."""

    def fail(agent: str, system: str, user: str) -> str:
        raise LLMError("provider down")

    llm, _ = _llm(fail)
    result = search.run(
        _state("alpha", "beta", "gamma"),
        llm=llm,
        retriever=ScriptedRetriever(CROWDED),
        config=SMALL,
    )
    assert "provider down" in result.errors[0].message
    assert result.candidates and result.early_stop.triggered


def test_no_features_goes_to_review() -> None:
    """Search with no features records an error and marks needs_review."""
    state = CaseState(case_id="S2", invention_text="t", cutoff_date=CUTOFF)
    result = search.run(state, retriever=ScriptedRetriever({}), config=SMALL)
    assert result.status == "needs_review"
    assert result.errors[0].agent == "search"


def test_missing_index_goes_to_review(tmp_path: Path) -> None:
    """Without a built index, the case is sent to review instead of crashing."""
    config = replace(Config(), data_dir=tmp_path)
    result = search.run(_state("alpha"), config=config)
    assert result.status == "needs_review"
    assert "index" in result.errors[0].message.lower()


def test_feature_text_is_wrapped_as_untrusted() -> None:
    """Feature text reaches the model only inside the untrusted-data fence (rule 6.7)."""
    llm, prompts = _llm(_rewrite_to("still nothing"))
    search.run(
        _state("alpha", "beta", "gamma"),
        llm=llm,
        retriever=ScriptedRetriever(CROWDED),
        config=replace(SMALL, search_max_retries=1),
    )
    assert "<<<UNTRUSTED source=invention features>>>" in prompts[0]
    assert "feature about gamma" in prompts[0]


def test_real_retriever_respects_cutoff_and_reruns_identically(
    fixture_retriever: Retriever,
) -> None:
    """On the fixture index: no late patents (rule 6.2), and a rerun is identical."""
    state = _state("fake battery charging", "implanted battery pad", "sodium cathode")
    llm = LLMClient(Config(fake_llm=True), fake_responder=fake_rewrite_responder)
    first = search.run(state, llm=llm, retriever=fixture_retriever, config=Config())
    second = search.run(state, llm=llm, retriever=fixture_retriever, config=Config())
    assert first.candidates
    assert {"FIX0011", "FIX0012"}.isdisjoint(c.patent_id for c in first.candidates)
    assert first.candidates == second.candidates
    assert first.search_attempts == second.search_attempts


@pytest.mark.parametrize(
    "text, problem",
    [
        ('{"queries": []}', "missing"),
        ('{"queries": [{"feature_id": "F1", "query": "a"}, {"feature_id": "F9", "query": "b"}]}', "not asked"),
        ("[1, 2]", "not valid JSON"),
    ],
)
def test_parse_rewrites_rejects_bad_answers(text: str, problem: str) -> None:
    """Missing ids, extra ids and wrong shapes are all rejected."""
    with pytest.raises(ValueError, match=problem):
        search.parse_rewrites(text, ["F1"])


def test_parse_rewrites_accepts_code_fence() -> None:
    """A fenced JSON answer is accepted."""
    text = '```json\n{"queries": [{"feature_id": "F1", "query": "new words"}]}\n```'
    assert search.parse_rewrites(text, ["F1"]) == {"F1": "new words"}


def test_initial_query_uses_terms_then_text() -> None:
    """The first query is the search terms, or the feature text when there are none."""
    assert search.initial_query(Feature(feature_id="F1", text="t", search_terms=["a", "b"])) == "a b"
    assert search.initial_query(Feature(feature_id="F1", text="the text")) == "the text"


def test_full_text_weight_gives_the_configured_share() -> None:
    """With share 0.5 the whole-text list weighs as much as all features together; 0 turns it off."""
    assert search.full_text_weight(6, 0.5) == pytest.approx(6.0)
    assert search.full_text_weight(4, 0.2) == pytest.approx(1.0)
    assert search.full_text_weight(6, 0.0) == 0.0
    with pytest.raises(ValueError):
        search.full_text_weight(3, 1.0)


def test_whole_text_query_adds_its_best_patent() -> None:
    """A patent only the whole description finds still reaches the top k, with no feature match."""
    retriever = ScriptedRetriever({"text": ["W"], "alpha": ["A"], "beta": ["B"]})
    llm, _ = _llm(_rewrite_to("unused"))
    config = replace(Config(), top_k=3)
    result = search.run(_state("alpha", "beta"), llm=llm, retriever=retriever, config=config)
    assert [c.patent_id for c in result.candidates][0] == "W"
    assert result.candidates[0].matched_feature_ids == []
    assert {"A", "B"} <= {c.patent_id for c in result.candidates}
    assert search.FULL_TEXT_QUERY in result.search_attempts[0].queries
    assert retriever.queries[0] == "text"


def test_share_zero_is_the_v1_behaviour() -> None:
    """With share 0 the whole text is never searched and fusion uses only the features."""
    retriever = ScriptedRetriever({"text": ["W"], "alpha": ["A"], "beta": ["B"]})
    llm, _ = _llm(_rewrite_to("unused"))
    config = replace(Config(), top_k=3, search_full_text_share=0.0)
    result = search.run(_state("alpha", "beta"), llm=llm, retriever=retriever, config=config)
    assert "W" not in {c.patent_id for c in result.candidates}
    assert "text" not in retriever.queries
    assert search.FULL_TEXT_QUERY not in result.search_attempts[0].queries


def test_whole_text_search_respects_the_cutoff(
    fixture_retriever: Retriever,
) -> None:
    """The whole-text query goes through the same date filter (rule 6.2)."""
    state = CaseState(
        case_id="S", invention_text="fake implanted battery charging pad sodium cathode preheater",
        cutoff_date=date(2020, 6, 2),
        features=[Feature(feature_id="F1", text="charging pad", search_terms=["charging pad"])],
    )
    llm, _ = _llm(_rewrite_to("charging"))
    result = search.run(state, llm=llm, retriever=fixture_retriever, config=Config(fake_llm=True))
    filing = {p: d for p, d in zip(fixture_retriever.index.patent_ids, fixture_retriever.index.filing_dates)}
    assert result.candidates
    assert all(filing[c.patent_id] < np.datetime64(state.cutoff_date) for c in result.candidates)


def test_a_crowded_out_feature_keeps_its_best_result() -> None:
    """F1 and F2 share A and B; with top_k=2, gamma's best (C) still takes a place, so F3 is covered."""
    retriever = ScriptedRetriever({"alpha": ["A", "B"], "beta": ["A", "B"], "gamma": ["C", "D"]})
    llm, prompts = _llm(_rewrite_to("unused"))
    result = search.run(_state("alpha", "beta", "gamma"), llm=llm, retriever=retriever, config=SMALL)
    assert [c.patent_id for c in result.candidates] == ["A", "C"]
    assert result.search_attempts[0].features_uncovered == []
    assert prompts == [] and not result.early_stop.triggered


def test_whole_text_results_cannot_crowd_out_a_feature() -> None:
    """A strong whole-text list fills the free places, but each feature keeps one."""
    retriever = ScriptedRetriever({"text": ["W1", "W2", "W3"], "alpha": ["A"], "beta": ["B"]})
    llm, _ = _llm(_rewrite_to("unused"))
    result = search.run(_state("alpha", "beta"), llm=llm, retriever=retriever, config=replace(Config(), top_k=3))
    ids = [c.patent_id for c in result.candidates]
    assert {"A", "B"} <= set(ids) and len(ids) == 3
    assert "W1" in ids and result.search_attempts[0].features_uncovered == []
    assert [c.rank for c in result.candidates] == [1, 2, 3]
    scores = [c.score for c in result.candidates]
    assert scores == sorted(scores, reverse=True)
