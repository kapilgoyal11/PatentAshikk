"""The llm wrapper: fake mode, usage records, cost, and prompt loading."""

from __future__ import annotations

import pytest

from patentscout.config import Config
from patentscout.llm import PROMPTS_DIR, LLMClient, read_prompt


def _fake_config(prices: dict | None = None) -> Config:
    """A fake-mode config, optionally with a price table."""
    return Config(fake_llm=True, model_prices=prices or {})


def test_fake_mode_returns_canned_answer_and_usage() -> None:
    """Fake mode returns the responder's text with a filled UsageRecord."""
    client = LLMClient(_fake_config(), fake_responder=lambda a, s, u: "canned answer")
    text, usage = client.complete("search", "system text", "user text")
    assert text == "canned answer"
    assert usage.agent == "search"
    assert usage.model == "claude-haiku-5-5"
    assert usage.input_tokens > 0
    assert usage.output_tokens == 2
    assert usage.seconds >= 0
    assert client.call_count == 1


def test_fake_mode_requires_responder() -> None:
    """Fake mode without a responder is a configuration error."""
    with pytest.raises(ValueError):
        LLMClient(_fake_config())


def test_cost_uses_configured_prices() -> None:
    """Cost comes from the per-MTok price table in config."""
    prices = {"claude-haiku-5-5": {"input": 1.0, "output": 5.0}}
    client = LLMClient(
        _fake_config(prices), fake_responder=lambda a, s, u: "one two three four"
    )
    _, usage = client.complete("search", "sys", "user words here")
    expected = (usage.input_tokens * 1.0 + usage.output_tokens * 5.0) / 1_000_000
    assert usage.cost == pytest.approx(expected)


def test_cost_is_zero_without_price() -> None:
    """An unknown model price records cost 0.0 instead of guessing."""
    client = LLMClient(_fake_config(), fake_responder=lambda a, s, u: "x")
    _, usage = client.complete("search", "sys", "user")
    assert usage.cost == 0.0


def test_read_prompt_reads_prompts_dir(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """read_prompt loads prompts/<name>.md."""
    (tmp_path / "search_query.md").write_text("prompt body", encoding="utf-8")
    monkeypatch.setattr("patentscout.llm.PROMPTS_DIR", tmp_path)
    assert read_prompt("search_query") == "prompt body"
    assert PROMPTS_DIR.name == "prompts"
