"""Config comes from the environment, with safe fallbacks."""

from __future__ import annotations

from pathlib import Path

import pytest

from patentscout.config import Config, load_config


def test_defaults_match_decisions() -> None:
    """Defaults mirror docs/decisions.md (D6, D9, D10, D11)."""
    config = Config()
    assert config.model == "claude-haiku-5-5"
    assert config.search_max_retries == 2
    assert config.red_team_extra_searches == 1
    assert config.llm_timeout_seconds == 120.0
    assert config.min_features == 3
    assert config.max_features == 8
    assert config.top_k == 20
    assert config.quote_fail_threshold == 0.5


def test_load_config_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every value can be set through the environment."""
    monkeypatch.setenv("PATENTSCOUT_MODEL", "claude-sonnet-5-5")
    monkeypatch.setenv("PATENTSCOUT_FAKE_LLM", "1")
    monkeypatch.setenv("PATENTSCOUT_TOP_K", "7")
    monkeypatch.setenv("DATA_DIR", "/tmp/ps-data")
    monkeypatch.setenv(
        "PATENTSCOUT_MODEL_PRICES",
        '{"claude-sonnet-5-5": {"input": 3.0, "output": 15.0}}',
    )
    config = load_config(env_file=None)
    assert config.model == "claude-sonnet-5-5"
    assert config.fake_llm is True
    assert config.top_k == 7
    assert config.data_dir == Path("/tmp/ps-data")
    assert config.price_for("claude-sonnet-5-5") == {"input": 3.0, "output": 15.0}


def test_bad_values_fall_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-numeric numbers and bad price JSON fall back instead of crashing."""
    monkeypatch.setenv("PATENTSCOUT_TOP_K", "twenty")
    monkeypatch.setenv("PATENTSCOUT_MODEL_PRICES", "not json")
    config = load_config(env_file=None)
    assert config.top_k == 20
    assert config.price_for(config.model) is None
