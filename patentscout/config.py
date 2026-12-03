"""All runtime settings, read from the environment. Owner: Kapil.

Every threshold, model name, price, path and retry limit lives here
(CLAUDE.md section 7). Values come from `.env` / the environment; the
defaults mirror `.env.example` and docs/decisions.md.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

logger = logging.getLogger(__name__)


def _env_float(name: str, default: float) -> float:
    """Read a float from the environment, falling back to a default."""
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        logger.warning("Ignoring non-numeric %s=%r; using %s", name, raw, default)
        return default


def _env_int(name: str, default: int) -> int:
    """Read an int from the environment, falling back to a default."""
    return int(_env_float(name, float(default)))


def _env_prices(name: str) -> dict[str, dict[str, float]]:
    """Read the per-model price table (USD per million tokens) as JSON."""
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Ignoring unparseable %s; costs will be recorded as 0.0", name)
        return {}
    if not isinstance(parsed, dict):
        logger.warning("%s is not a JSON object; costs will be recorded as 0.0", name)
        return {}
    return parsed


@dataclass(frozen=True)
class Config:
    """Immutable snapshot of every PatentAshikk setting."""

    # Model provider (D6)
    model: str = "claude-haiku-5-5"
    fake_llm: bool = False
    anthropic_api_key: str = ""
    model_prices: dict[str, dict[str, float]] = field(default_factory=dict)

    # Data locations (D14)
    data_dir: Path = Path("./data")

    # Retry limits and timeout (D10)
    search_max_retries: int = 2
    red_team_extra_searches: int = 1
    quote_reask_limit: int = 1
    invalid_output_retries: int = 1
    llm_timeout_seconds: float = 120.0
    llm_max_output_tokens: int = 8192

    # Feature Parser limits (D9)
    min_features: int = 3
    max_features: int = 8

    # Search (proposal top 20; D7, D8)
    top_k: int = 20
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    rrf_k: int = 60
    search_full_text_share: float = 0.5
    fusion_weight_keyword: float = 1.0
    fusion_weight_semantic: float = 1.0

    # Early stop (D11)
    quote_fail_threshold: float = 0.5

    # Test case rewrites
    overlap_threshold: float = 0.4

    # Budget cap per evaluation run (D16); 0 means not yet set
    budget_cap_usd: float = 0.0

    # Evaluation (proposal section 5.2)
    single_model_max_steps: int = 10
    single_model_max_output_tokens: int = 8192
    eval_feature_sample_per_domain: int = 15
    eval_misses_per_case: int = 5
    eval_sample_seed: int = 20261121

    def price_for(self, model: str) -> dict[str, float] | None:
        """Return the input/output prices for a model, or None if unknown."""
        entry = self.model_prices.get(model)
        if entry is None:
            return None
        try:
            return {"input": float(entry["input"]), "output": float(entry["output"])}
        except (KeyError, TypeError, ValueError):
            logger.warning("Malformed price entry for %s; treating as unknown", model)
            return None


def load_config(env_file: str | os.PathLike[str] | None = ".env") -> Config:
    """Build a Config from the environment, loading `env_file` first if present."""
    if env_file is not None:
        load_dotenv(env_file, override=False)
    return Config(
        model=os.environ.get("PATENTSCOUT_MODEL", "claude-haiku-5-5"),
        fake_llm=os.environ.get("PATENTSCOUT_FAKE_LLM", "0") == "1",
        anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
        model_prices=_env_prices("PATENTSCOUT_MODEL_PRICES"),
        data_dir=Path(os.environ.get("DATA_DIR", "./data")),
        search_max_retries=_env_int("PATENTSCOUT_SEARCH_MAX_RETRIES", 2),
        red_team_extra_searches=_env_int("PATENTSCOUT_RED_TEAM_EXTRA_SEARCHES", 1),
        quote_reask_limit=_env_int("PATENTSCOUT_QUOTE_REASK_LIMIT", 1),
        invalid_output_retries=_env_int("PATENTSCOUT_INVALID_OUTPUT_RETRIES", 1),
        llm_timeout_seconds=_env_float("PATENTSCOUT_LLM_TIMEOUT_SECONDS", 120.0),
        llm_max_output_tokens=_env_int("PATENTSCOUT_LLM_MAX_OUTPUT_TOKENS", 8192),
        min_features=_env_int("PATENTSCOUT_MIN_FEATURES", 3),
        max_features=_env_int("PATENTSCOUT_MAX_FEATURES", 8),
        top_k=_env_int("PATENTSCOUT_TOP_K", 20),
        embedding_model=os.environ.get(
            "PATENTSCOUT_EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"
        ),
        rrf_k=_env_int("PATENTSCOUT_RRF_K", 60),
        search_full_text_share=_env_float("PATENTSCOUT_SEARCH_FULL_TEXT_SHARE", 0.5),
        fusion_weight_keyword=_env_float("PATENTSCOUT_FUSION_WEIGHT_KEYWORD", 1.0),
        fusion_weight_semantic=_env_float("PATENTSCOUT_FUSION_WEIGHT_SEMANTIC", 1.0),
        quote_fail_threshold=_env_float("PATENTSCOUT_QUOTE_FAIL_THRESHOLD", 0.5),
        overlap_threshold=_env_float("PATENTSCOUT_OVERLAP_THRESHOLD", 0.4),
        budget_cap_usd=_env_float("PATENTSCOUT_BUDGET_CAP_USD", 0.0),
        single_model_max_steps=_env_int("PATENTSCOUT_SINGLE_MODEL_MAX_STEPS", 10),
        single_model_max_output_tokens=_env_int(
            "PATENTSCOUT_SINGLE_MODEL_MAX_OUTPUT_TOKENS", 8192
        ),
        eval_feature_sample_per_domain=_env_int("PATENTSCOUT_EVAL_FEATURE_SAMPLE_PER_DOMAIN", 15),
        eval_misses_per_case=_env_int("PATENTSCOUT_EVAL_MISSES_PER_CASE", 5),
        eval_sample_seed=_env_int("PATENTSCOUT_EVAL_SAMPLE_SEED", 20261121),
    )
