"""Shared offline fixtures: synthetic patents and cases, no network, no key."""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path

import pytest

from patentscout.agents import comparison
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
