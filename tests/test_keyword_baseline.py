"""Keyword baseline: same collection, same date filter, top 20, no model at all."""

from __future__ import annotations

import inspect
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from patentscout.baselines import keyword
from patentscout.config import Config
from patentscout.llm import LLMClient
from patentscout.state import CaseState
from patentscout.tools.retrieval import Retriever

CASE = CaseState(
    case_id="K1",
    invention_text="A fake implanted battery charged by an inductive charging pad",
    cutoff_date=date(2021, 1, 1),
)


@pytest.fixture()
def loaded_retriever(tmp_path: Path, fixture_retriever: Retriever) -> Retriever:
    """The fixture index loaded from disk with an embedder that must never run."""

    def refuse(texts: list[str]) -> np.ndarray:
        raise AssertionError("the keyword baseline must not use an embedding model")

    fixture_retriever.index.save(tmp_path / "index")
    return Retriever.load(replace(Config(), data_dir=tmp_path), embedder=refuse)


def test_keyword_baseline_makes_no_model_call(
    monkeypatch: pytest.MonkeyPatch, loaded_retriever: Retriever
) -> None:
    """No language model and no embedding model is used."""

    def forbidden(*args, **kwargs):
        raise AssertionError("the keyword baseline must not call a model")

    monkeypatch.setattr(LLMClient, "__init__", forbidden)
    monkeypatch.setattr(LLMClient, "complete", forbidden)
    result = keyword.run(CASE, retriever=loaded_retriever, config=Config())
    assert result.candidates
    source = inspect.getsource(keyword)
    assert "llm" not in source.replace("no language model", "")
    assert "anthropic" not in source


def test_keyword_baseline_date_filter_top_k_and_method(loaded_retriever: Retriever) -> None:
    """Only patents filed before the cutoff, at most top_k, all keyword results."""
    result = keyword.run(CASE, retriever=loaded_retriever, config=replace(Config(), top_k=3))
    ids = [c.patent_id for c in result.candidates]
    assert "FIX0012" not in ids, "the closest match was filed after the cutoff"
    assert len(ids) <= 3
    assert {c.method for c in result.candidates} == {"keyword"}
    assert result.search_attempts[0].queries == [CASE.invention_text]


def test_keyword_baseline_reruns_identically(loaded_retriever: Retriever) -> None:
    """The same input gives the same ranked list."""
    first = keyword.run(CASE, retriever=loaded_retriever, config=Config())
    second = keyword.run(CASE, retriever=loaded_retriever, config=Config())
    assert first.candidates == second.candidates


def test_keyword_baseline_finds_late_patent_without_cutoff(loaded_retriever: Retriever) -> None:
    """FIX0012 is the best keyword match when allowed, so excluding it is the filter's doing."""
    later = CASE.model_copy(update={"cutoff_date": date(2030, 1, 1)})
    result = keyword.run(later, retriever=loaded_retriever, config=Config())
    assert result.candidates[0].patent_id == "FIX0012"
