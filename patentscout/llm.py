"""The single wrapper for every model call (CLAUDE.md section 7). Owner: Kapil.

Two modes:
- real: calls the Anthropic API with the configured timeout and one retry.
- fake: returns canned answers registered by tests. No key, no network.

Every call returns the text plus a UsageRecord (tokens, cost, seconds).
Prompts are loaded from `prompts/` with `read_prompt`; no prompt text in code.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Callable, Optional

from patentscout.config import Config
from patentscout.state import UsageRecord

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

FakeResponder = Callable[[str, str, str], str]


class LLMError(Exception):
    """Raised when a model call fails after its one retry."""


def read_prompt(name: str) -> str:
    """Return the text of prompts/<name>.md."""
    path = PROMPTS_DIR / f"{name}.md"
    return path.read_text(encoding="utf-8")


class LLMClient:
    """One client for all model calls, in real or fake mode."""

    def __init__(self, config: Config, fake_responder: FakeResponder | None = None):
        """Build a client; fake mode needs a responder (agent, system, user) -> text."""
        self.config = config
        self.fake_responder = fake_responder
        self.call_count = 0
        if config.fake_llm and fake_responder is None:
            raise ValueError("fake_llm is on but no fake_responder was given")

    def complete(
        self, agent: str, system: str, user: str, max_tokens: Optional[int] = None
    ) -> tuple[str, UsageRecord]:
        """Run one model call for `agent`; return the text and its UsageRecord.

        `max_tokens` defaults to the configured output limit for every agent.
        """
        max_tokens = max_tokens or self.config.llm_max_output_tokens
        start = time.monotonic()
        if self.config.fake_llm:
            text, input_tokens, output_tokens = self._fake_complete(agent, system, user)
        else:
            text, input_tokens, output_tokens = self._real_complete(
                system, user, max_tokens
            )
        seconds = time.monotonic() - start
        usage = UsageRecord(
            agent=agent,
            model=self.config.model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost=self._cost(input_tokens, output_tokens),
            seconds=seconds,
        )
        self.call_count += 1
        return text, usage

    def _fake_complete(self, agent: str, system: str, user: str) -> tuple[str, int, int]:
        """Return a canned answer with rough token counts."""
        assert self.fake_responder is not None
        text = self.fake_responder(agent, system, user)
        return text, len((system + user).split()), len(text.split())

    def _real_complete(
        self, system: str, user: str, max_tokens: int
    ) -> tuple[str, int, int]:
        """Call the Anthropic API with the configured timeout and one retry.

        No sampling parameters are sent: API version 2026-10-21 rejects
        temperature, top_p and top_k with a 400, even at default values (D6).
        """
        import anthropic

        client = anthropic.Anthropic(
            api_key=self.config.anthropic_api_key,
            timeout=self.config.llm_timeout_seconds,
            max_retries=0,
        )
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                message = client.messages.create(
                    model=self.config.model,
                    max_tokens=max_tokens,
                    system=system,
                    messages=[{"role": "user", "content": user}],
                )
                text = "".join(
                    block.text for block in message.content if block.type == "text"
                )
                if getattr(message, "stop_reason", None) == "max_tokens":
                    logger.warning(
                        "Model output was cut off at max_tokens=%d; the answer is incomplete",
                        max_tokens,
                    )
                return text, message.usage.input_tokens, message.usage.output_tokens
            except anthropic.APIError as error:
                last_error = error
                logger.warning("Model call failed (attempt %d): %s", attempt + 1, error)
        raise LLMError(f"Model call failed after retry: {last_error}")

    def _cost(self, input_tokens: int, output_tokens: int) -> float:
        """Compute cost in USD from the configured per-MTok prices."""
        prices = self.config.price_for(self.config.model)
        if prices is None:
            logger.warning(
                "No price configured for %s; recording cost 0.0", self.config.model
            )
            return 0.0
        return (
            input_tokens * prices["input"] + output_tokens * prices["output"]
        ) / 1_000_000
