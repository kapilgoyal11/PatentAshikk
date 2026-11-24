"""Feature Parser agent. Owner: Ishaan.

Proposal section 5.1: the plain-English invention description goes in; a
numbered list of key features, each with search terms, comes out. This is the
planning step: each feature becomes its own query for the Search agent.

How it works:
1. The invention text is untrusted and is fenced by `patentscout.safety`
   before it enters the prompt (rule 6.7).
2. One model call (prompts/feature_parser*.md) returns JSON: a vague flag,
   a reason, and features with search terms in everyday and patent wording.
3. The answer is parsed into a Pydantic model. Output that does not parse is
   retried once, then recorded as an error and the case goes to the reviewer
   (D10, `invalid_output_retries`).
4. Limits are enforced in code, not trusted to the model (D9): fewer than
   `min_features` usable features, or the model's own vague flag, triggers
   the early stop with no feature list; more than `max_features` are cut.
5. Feature ids F1, F2, ... are assigned in code.
6. Exact identifiers are kept in code (iteration 1, docs/iteration_log.md):
   a formula or code from the input (a token mixing letters and digits, such
   as "LiPF6" or "NCM811") that a feature's text names but its search terms
   dropped is added back as its own search term, because keyword search
   matches the exact string. Only identifiers that occur in the input are
   added, so the model cannot introduce new ones this way.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from string import Template
from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError

from patentscout.config import Config, load_config
from patentscout.llm import LLMClient, LLMError, read_prompt
from patentscout.safety import wrap_untrusted
from patentscout.state import CaseError, CaseState, EarlyStop, Feature, UsageRecord

logger = logging.getLogger(__name__)

AGENT = "feature_parser"
_SOURCE = "inventor description"
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-]*[A-Za-z0-9]")


class _ModelFeature(BaseModel):
    """One feature as the model returns it."""

    text: str
    search_terms: list[str] = Field(min_length=1)


class _ModelAnswer(BaseModel):
    """The model's whole answer for one invention description."""

    too_vague: bool
    vague_reason: str = ""
    features: list[_ModelFeature] = Field(default_factory=list)


def parse_answer(text: str) -> _ModelAnswer:
    """Parse the model's JSON answer; raise ValueError if it is not valid."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in model output")
    try:
        return _ModelAnswer.model_validate_json(text[start : end + 1])
    except ValidationError as error:
        raise ValueError(f"model output does not match the schema: {error}") from error


def _clean_terms(terms: list[str]) -> list[str]:
    """Strip whitespace and drop empty or case-insensitive duplicate terms."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for term in terms:
        term = " ".join(term.split())
        if term and term.lower() not in seen:
            seen.add(term.lower())
            cleaned.append(term)
    return cleaned


def exact_identifiers(text: str) -> list[str]:
    """Formulas and codes in `text`: tokens that mix letters and digits, in order."""
    found: dict[str, str] = {}
    for token in _TOKEN.findall(text):
        if any(c.isdigit() for c in token) and any(c.isalpha() for c in token):
            found.setdefault(token.lower(), token)
    return list(found.values())


def keep_identifiers(feature_text: str, terms: list[str], identifiers: list[str]) -> list[str]:
    """Add input identifiers named in the feature text but missing from its terms."""
    joined = " ".join(terms).lower()
    named = set(t.lower() for t in _TOKEN.findall(feature_text))
    missing = [i for i in identifiers if i.lower() in named and i.lower() not in joined]
    return terms + missing


def to_features(
    answer: _ModelAnswer, max_features: int, source_text: str = ""
) -> list[Feature]:
    """Turn the model's features into numbered Features, keeping only usable ones."""
    identifiers = exact_identifiers(source_text)
    usable: list[tuple[str, list[str]]] = []
    for item in answer.features:
        text = " ".join(item.text.split())
        terms = _clean_terms(item.search_terms)
        if text and terms:
            usable.append((text, keep_identifiers(text, terms, identifiers)))
    if len(usable) > max_features:
        logger.warning(
            "Feature Parser: model gave %d features; keeping the first %d (D9)",
            len(usable),
            max_features,
        )
    return [
        Feature(feature_id=f"F{i + 1}", text=text, search_terms=terms)
        for i, (text, terms) in enumerate(usable[:max_features])
    ]


def _vague_reason(model_reason: str, found: int, config: Config) -> str:
    """Build the early-stop reason shown to the reviewer for a vague input."""
    detail = model_reason.strip().rstrip(".")
    if not detail:
        detail = f"only {found} concrete technical feature(s) could be identified"
    return (
        f"Input too vague: {detail}. At least {config.min_features} concrete "
        "technical features are needed to search (D9, D11b)."
    )


def _error(message: str) -> CaseError:
    """Build a CaseError for this agent and log it."""
    logger.warning("Feature Parser: %s", message)
    return CaseError(agent=AGENT, message=message, timestamp=datetime.now(timezone.utc))


def _ask(
    llm: LLMClient, config: Config, invention_text: str
) -> tuple[Optional[_ModelAnswer], list[UsageRecord], str]:
    """Ask the model, retrying invalid output; return (answer, usage, error message)."""
    system = Template(read_prompt("feature_parser")).substitute(
        min_features=config.min_features, max_features=config.max_features
    )
    user = Template(read_prompt("feature_parser_user")).substitute(
        invention=wrap_untrusted(invention_text, _SOURCE)
    )
    retry = Template(read_prompt("feature_parser_retry"))
    usage: list[UsageRecord] = []
    prompt = user
    problem = ""
    for attempt in range(1 + config.invalid_output_retries):
        try:
            text, record = llm.complete(AGENT, system, prompt)
        except LLMError as error:
            return None, usage, f"Model call failed: {error}"
        usage.append(record)
        try:
            return parse_answer(text), usage, ""
        except ValueError as error:
            problem = str(error)
            logger.info(
                "Feature Parser: invalid output on attempt %d: %s", attempt + 1, problem
            )
            prompt = f"{user}\n\n{retry.substitute(problem=problem)}"
    message = (
        f"Invalid model output after {config.invalid_output_retries} "
        f"retry; case sent to the reviewer. Last problem: {problem}"
    )
    return None, usage, message


def run(
    state: CaseState,
    *,
    llm: Optional[LLMClient] = None,
    config: Optional[Config] = None,
) -> CaseState:
    """Fill `features`, or trigger the early stop when the input is too vague."""
    config = config or load_config()
    if not state.invention_text.strip():
        stop = EarlyStop(triggered=True, reason=_vague_reason("", 0, config))
        return state.model_copy(update={"early_stop": stop})

    llm = llm or LLMClient(config)
    answer, usage, error = _ask(llm, config, state.invention_text)
    updates: dict[str, Any] = {"usage": state.usage + usage}
    if answer is None:
        updates["errors"] = state.errors + [_error(error)]
        updates["status"] = "needs_review"
        return state.model_copy(update=updates)

    features = to_features(answer, config.max_features, state.invention_text)
    if answer.too_vague or len(features) < config.min_features:
        reason = answer.vague_reason if answer.too_vague else ""
        updates["early_stop"] = EarlyStop(
            triggered=True, reason=_vague_reason(reason, len(features), config)
        )
        logger.info("Feature Parser on %s: early stop, input too vague", state.case_id)
        return state.model_copy(update=updates)

    logger.info("Feature Parser on %s: %d features", state.case_id, len(features))
    updates["features"] = features
    return state.model_copy(update=updates)
