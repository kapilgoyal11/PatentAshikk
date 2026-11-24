"""The llm wrapper: fake mode, usage records, cost, and prompt loading."""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest

from patentscout.config import Config
from patentscout.llm import PROMPTS_DIR, LLMClient, LLMError, read_prompt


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


class _FakeMessages:
    """Records messages.create calls; fails the first `failures` times."""

    def __init__(self, failures: int, stop_reason: str = "end_turn") -> None:
        self.failures = failures
        self.stop_reason = stop_reason
        self.calls: list[dict] = []

    def create(self, **kwargs):
        """Record the request and return a minimal SDK-shaped message."""
        import anthropic

        self.calls.append(kwargs)
        if len(self.calls) <= self.failures:
            raise anthropic.APIConnectionError(request=None)
        block = SimpleNamespace(type="text", text="real answer")
        usage = SimpleNamespace(input_tokens=11, output_tokens=3)
        return SimpleNamespace(content=[block], usage=usage, stop_reason=self.stop_reason)


def _patch_sdk(
    monkeypatch: pytest.MonkeyPatch, failures: int, stop_reason: str = "end_turn"
) -> _FakeMessages:
    """Replace anthropic.Anthropic with a client whose messages are recorded."""
    import anthropic

    messages = _FakeMessages(failures, stop_reason)
    monkeypatch.setattr(
        anthropic, "Anthropic", lambda **kwargs: SimpleNamespace(messages=messages)
    )
    return messages


def test_real_mode_request_matches_installed_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real mode sends only arguments the pinned SDK accepts, and no sampling."""
    from anthropic.resources.messages import Messages

    messages = _patch_sdk(monkeypatch, failures=0)
    client = LLMClient(Config(fake_llm=False, anthropic_api_key="test-key"))
    text, usage = client.complete("search", "system text", "user text")

    assert text == "real answer"
    assert (usage.input_tokens, usage.output_tokens) == (11, 3)
    request = messages.calls[0]
    accepted = set(inspect.signature(Messages.create).parameters) - {"self"}
    assert set(request) <= accepted, set(request) - accepted
    assert {"temperature", "top_p", "top_k"}.isdisjoint(request)
    assert request["model"] == "claude-haiku-5-5"
    assert request["system"] == "system text"


def test_real_mode_retries_once_then_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """One retry after an API error (D10); a second failure raises LLMError."""
    recovered = _patch_sdk(monkeypatch, failures=1)
    client = LLMClient(Config(fake_llm=False, anthropic_api_key="test-key"))
    assert client.complete("search", "s", "u")[0] == "real answer"
    assert len(recovered.calls) == 2

    failing = _patch_sdk(monkeypatch, failures=5)
    with pytest.raises(LLMError):
        client.complete("search", "s", "u")
    assert len(failing.calls) == 2


def test_real_mode_warns_when_output_is_cut_off(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A reply stopped by the token limit is logged, so a truncated answer is visible."""
    messages = _patch_sdk(monkeypatch, failures=0, stop_reason="max_tokens")
    client = LLMClient(Config(fake_llm=False, anthropic_api_key="test-key"))
    with caplog.at_level("WARNING"):
        client.complete("single_model", "system", "user", max_tokens=99)
    assert messages.calls[0]["max_tokens"] == 99
    assert "cut off at max_tokens=99" in caplog.text


def test_real_mode_uses_configured_output_limit_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Agents that pass no limit get the configured one (8192 by default); an explicit limit wins."""
    messages = _patch_sdk(monkeypatch, failures=0)
    client = LLMClient(Config(fake_llm=False, anthropic_api_key="test-key"))
    client.complete("comparison", "system", "user")
    client.complete("single_model", "system", "user", max_tokens=99)
    assert [call["max_tokens"] for call in messages.calls] == [8192, 99]
    custom = LLMClient(Config(fake_llm=False, anthropic_api_key="test-key", llm_max_output_tokens=4000))
    custom.complete("report_writer", "system", "user")
    assert messages.calls[-1]["max_tokens"] == 4000
