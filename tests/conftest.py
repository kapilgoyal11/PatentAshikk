"""Shared offline fixtures: synthetic patents and cases, no network, no key."""

from __future__ import annotations

import functools
import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pytest

from patentscout.agents import search
from patentscout.config import Config
from patentscout.llm import LLMClient
from patentscout.state import PatentRecord
from patentscout.tools.retrieval import Retriever
from patentscout.testcase import TestCase, load_testcase

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture()
def collection() -> list[PatentRecord]:
    """The 12 synthetic fixture patents."""
    raw = json.loads((FIXTURES_DIR / "patents.json").read_text(encoding="utf-8"))
    return [PatentRecord.model_validate(entry) for entry in raw]


@pytest.fixture()
def collection_by_id(collection: list[PatentRecord]) -> dict[str, PatentRecord]:
    """The fixture patents keyed by patent_id."""
    return {patent.patent_id: patent for patent in collection}


@pytest.fixture()
def config() -> Config:
    """A default config that never touches .env."""
    return Config(fake_llm=False)


@pytest.fixture()
def fixcase1() -> TestCase:
    """The normal fixture case."""
    return load_testcase(FIXTURES_DIR / "cases" / "FIXCASE1.json")


@pytest.fixture()
def fixcase2() -> TestCase:
    """The deliberately vague fixture case."""
    return load_testcase(FIXTURES_DIR / "cases" / "FIXCASE2.json")


FAKE_EMBEDDING_DIM = 64


def fake_embedder(texts: list[str]) -> np.ndarray:
    """Deterministic offline embedder: hashed bag of words, L2-normalized."""
    vectors = np.zeros((len(texts), FAKE_EMBEDDING_DIM), dtype=np.float32)
    for row, text in enumerate(texts):
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            bucket = int(hashlib.md5(word.encode()).hexdigest(), 16) % FAKE_EMBEDDING_DIM
            vectors[row, bucket] += 1.0
        norm = np.linalg.norm(vectors[row])
        if norm:
            vectors[row] /= norm
    return vectors


@pytest.fixture()
def fixture_retriever(collection: list[PatentRecord]) -> Retriever:
    """A real Retriever over the 12 fixture patents, with the fake embedder."""
    return Retriever(Config(), collection, embedder=fake_embedder)


def fake_rewrite_responder(agent: str, system: str, user: str) -> str:
    """Answer a Search rewrite prompt: query = the feature ids' fixture-friendly words."""
    feature_ids = user.strip().splitlines()[-1].split(": ", 1)[1].split(", ")
    return json.dumps(
        {"queries": [{"feature_id": fid, "query": "fake battery cell charging"} for fid in feature_ids]}
    )


@pytest.fixture()
def fake_search(monkeypatch: pytest.MonkeyPatch, collection: list[PatentRecord]) -> None:
    """Run the real Search agent on the fixture index and a fake rewrite model.

    Added by Kapil's Search stage so whole-graph tests stay offline.
    """
    config = Config(fake_llm=True)
    llm = LLMClient(config, fake_responder=fake_rewrite_responder)
    retriever = Retriever(config, collection, embedder=fake_embedder)
    monkeypatch.setattr(
        search,
        "run",
        functools.partial(search.run, llm=llm, retriever=retriever, config=config),
    )
