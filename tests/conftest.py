"""Shared offline fixtures: synthetic patents and cases, no network, no key."""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path

import pytest

from patentscout.agents import comparison, feature_parser
from patentscout.config import Config
from patentscout.llm import LLMClient
from patentscout.state import PatentRecord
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
