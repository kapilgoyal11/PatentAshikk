"""Shared offline fixtures: synthetic patents and cases, no network, no key."""

from __future__ import annotations

import functools
import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pytest

from patentscout.agents import comparison, feature_parser, red_team, report_writer, search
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


@pytest.fixture()
def fake_comparison(
    monkeypatch: pytest.MonkeyPatch, collection_by_id: dict[str, PatentRecord]
) -> None:
    """Run the real Comparison agent on a fake model and the fixture patents.

    Added by Hamdan's Comparison stage so whole-graph tests stay offline: the
    fake model quotes each candidate's first claim for the first feature.
    """

    def responder(agent: str, system: str, user: str) -> str:
        """Answer one comparison prompt with a verifiable quote."""
        patent_id = re.search(r"source=patent (\S+) claims", user).group(1)
        feature_ids = user.strip().splitlines()[-1].split(": ", 1)[1].split(", ")
        quote = collection_by_id[patent_id].claims[0].text
        matches = [
            {"feature_id": fid, "verdict": "covered", "quote": quote}
            if i == 0
            else {"feature_id": fid, "verdict": "not_covered", "quote": None}
            for i, fid in enumerate(feature_ids)
        ]
        return json.dumps({"matches": matches})

    config = Config(fake_llm=True)
    llm = LLMClient(config, fake_responder=responder)
    monkeypatch.setattr(
        comparison,
        "run",
        functools.partial(
            comparison.run, llm=llm, collection=collection_by_id, config=config
        ),
    )


@pytest.fixture()
def fake_feature_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the real Feature Parser on a fake model, so whole-graph tests stay offline.

    Added by Ishaan's Feature Parser stage: the fake model makes one feature
    per sentence of at least five words, and calls the input vague when
    fewer than three such sentences exist.
    """

    def responder(agent: str, system: str, user: str) -> str:
        """Answer one Feature Parser prompt from the fenced invention text."""
        text = re.search(r">>>\n(.*)\n<<<END UNTRUSTED>>>", user, re.S).group(1)
        sentences = [s.strip() for s in re.split(r"[.;]\s*", text) if s.strip()]
        features = [
            {"text": s, "search_terms": [w.lower() for w in s.split()[:4]]}
            for s in sentences
            if len(s.split()) >= 5
        ]
        if len(features) < 3:
            return json.dumps(
                {"too_vague": True, "vague_reason": "no concrete parts named", "features": []}
            )
        return json.dumps({"too_vague": False, "vague_reason": "", "features": features})

    config = Config(fake_llm=True)
    llm = LLMClient(config, fake_responder=responder)
    monkeypatch.setattr(
        feature_parser,
        "run",
        functools.partial(feature_parser.run, llm=llm, config=config),
    )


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


@pytest.fixture()
def fake_red_team(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the real Red Team agent on a fake model, so whole-graph tests stay offline.

    Added by Karan's Red Team stage: the fake model gives a short plain
    explanation and never asks for an extra search.
    """

    def responder(agent: str, system: str, user: str) -> str:
        """Answer one Red Team prompt with a rule-abiding explanation."""
        return json.dumps(
            {
                "reasoning": "This patent has the most verified claim support for the listed features.",
                "extra_search": None,
            }
        )

    config = Config(fake_llm=True)
    llm = LLMClient(config, fake_responder=responder)
    monkeypatch.setattr(
        red_team,
        "run",
        functools.partial(red_team.run, llm=llm, config=config),
    )



@pytest.fixture()
def fake_report_writer(
    monkeypatch: pytest.MonkeyPatch, collection_by_id: dict[str, PatentRecord]
) -> None:
    """Run the real Report Writer on a fake model and the fixture patents.

    Added by Siddharth's Report Writer stage so whole-graph tests stay offline:
    the fake model writes one plain statement per evidence label it is offered.
    """

    def responder(agent: str, system: str, user: str) -> str:
        """Answer one Report Writer prompt with one cited statement per label."""
        labels = re.search(r"Labels you may cite: (.*)", user).group(1).split(", ")
        statements = [
            {"text": f"Evidence row {label} shows verified claim support.", "evidence": [label]}
            for label in labels
        ]
        return json.dumps({"statements": statements})

    config = Config(fake_llm=True)
    llm = LLMClient(config, fake_responder=responder)
    monkeypatch.setattr(
        report_writer,
        "run",
        functools.partial(
            report_writer.run, llm=llm, collection=collection_by_id, config=config
        ),
    )
