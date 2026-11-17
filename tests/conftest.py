"""Shared offline fixtures: synthetic patents and cases, no network, no key."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from patentscout.config import Config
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
