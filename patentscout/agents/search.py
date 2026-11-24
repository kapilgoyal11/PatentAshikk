"""Search agent. Owner: Kapil.

From the proposal (section 5.1): one query per feature, top 20 candidates,
then a self-check of whether every feature has candidates. Weak features get
a model-rewritten query and are searched again, at most
`config.search_max_retries` times (D10). Every pass is recorded as a
SearchAttempt.

How it works:
1. Each feature's query (its search terms, or its text if it has none) runs
   through combined keyword + meaning-based search with the date filter. The
   whole invention text also runs once as its own query: v1 showed that the
   per-feature queries alone lose the exact wording a full description
   carries, and found half as many cited patents as plain keyword search.
2. The per-feature result lists and the whole-text list are fused by
   weighted reciprocal rank fusion, in code. The whole-text list gets
   `config.search_full_text_share` of the total weight (0.5: as much as all
   features together; 0: off). The top-k list first keeps, for each feature,
   its result with the best fused score, so every feature that found anything
   stays covered; the remaining places go to the highest fused scores. A
   candidate's `matched_feature_ids` are the features whose own list
   contained it.
3. Self-check: a feature is uncovered when none of the final top-k came from
   its query. Only uncovered features are rewritten and searched again.
4. A feature still uncovered after all retries triggers the early stop:
   evidence unclear (D11b).

The model only rewrites query words. Retrieval, scoring, fusion, ranking and
the coverage check are code (CLAUDE.md section 6.1).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from string import Template
from typing import Any, Optional, Sequence

from pydantic import BaseModel, ValidationError

from patentscout.config import Config, load_config
from patentscout.llm import LLMClient, LLMError, read_prompt
from patentscout.safety import wrap_untrusted
from patentscout.state import (
    Candidate,
    CaseError,
    CaseState,
    EarlyStop,
    Feature,
    SearchAttempt,
    UsageRecord,
)
from patentscout.tools.retrieval import (
    IndexMismatchError,
    Retriever,
    reciprocal_rank_fusion,
)

logger = logging.getLogger(__name__)

AGENT = "search"
_SOURCE = "invention features"


class _Rewrite(BaseModel):
    """One rewritten query from the model."""

    feature_id: str
    query: str


class _RewriteAnswer(BaseModel):
    """The model's full rewrite answer."""

    queries: list[_Rewrite]


FULL_TEXT_QUERY = "whole invention text"


def initial_query(feature: Feature) -> str:
    """The first query for a feature: its search terms, else its text."""
    terms = " ".join(t.strip() for t in feature.search_terms if t.strip())
    return terms or feature.text


def parse_rewrites(text: str, expected_ids: Sequence[str]) -> dict[str, str]:
    """Parse and check the model's rewrite JSON; raise ValueError if unusable."""
    body = text.strip()
    if body.startswith("```"):
        body = body.strip("`").removeprefix("json").strip()
    try:
        answer = _RewriteAnswer.model_validate(json.loads(body))
    except (json.JSONDecodeError, ValidationError) as error:
        raise ValueError(f"not valid JSON in the required format ({error})") from error
    rewrites = {r.feature_id: r.query.strip() for r in answer.queries}
    missing = [fid for fid in expected_ids if not rewrites.get(fid)]
    if missing:
        raise ValueError(f"missing or empty query for {', '.join(missing)}")
    extra = sorted(set(rewrites) - set(expected_ids))
    if extra:
        raise ValueError(f"queries for features that were not asked for: {', '.join(extra)}")
    return {fid: rewrites[fid] for fid in expected_ids}


def full_text_weight(feature_count: int, share: float) -> float:
    """RRF weight for the whole-text list so it holds `share` of the total weight."""
    if not 0.0 <= share < 1.0:
        raise ValueError(f"search_full_text_share must be at least 0 and below 1, got {share}")
    return feature_count * share / (1.0 - share)


def fuse_feature_results(
    per_feature: dict[str, list[Candidate]],
    feature_order: Sequence[str],
    config: Config,
    full_text: Sequence[Candidate] = (),
) -> list[Candidate]:
    """Fuse feature and whole-text results into one top-k list that keeps every feature covered.

    Each feature first keeps its best-scoring result (the proposal's coverage
    rule); the remaining places go to the highest fused scores.
    """
    ordered = [fid for fid in feature_order if fid in per_feature]
    ranked_ids = [[c.patent_id for c in per_feature[fid]] for fid in ordered]
    lists, weights = list(ranked_ids), [1.0] * len(ranked_ids)
    whole_weight = full_text_weight(len(ordered), config.search_full_text_share)
    if full_text and whole_weight > 0:
        lists.append([c.patent_id for c in full_text])
        weights.append(whole_weight)
    fused = reciprocal_rank_fusion(lists, weights, config.rrf_k)
    scores = dict(fused)
    chosen = _reserve_one_per_feature(ranked_ids, scores, config.top_k)
    for patent_id, _ in fused:
        if len(chosen) >= config.top_k:
            break
        chosen.add(patent_id)
    final = [(pid, score) for pid, score in fused if pid in chosen]
    candidates = []
    for rank, (patent_id, score) in enumerate(final, start=1):
        matched = [fid for fid, ids in zip(ordered, ranked_ids) if patent_id in ids]
        candidates.append(
            Candidate(
                patent_id=patent_id,
                rank=rank,
                score=score,
                matched_feature_ids=matched,
                method="combined",
            )
        )
    return candidates


def _reserve_one_per_feature(
    ranked_ids: Sequence[Sequence[str]], scores: dict[str, float], top_k: int
) -> set[str]:
    """For each feature not yet covered, keep its result with the highest fused score."""
    chosen: set[str] = set()
    for ids in ranked_ids:
        if len(chosen) >= top_k or not ids or chosen & set(ids):
            continue
        chosen.add(max(ids, key=lambda pid: (scores[pid], -ids.index(pid))))
    return chosen


def uncovered_features(candidates: Sequence[Candidate], feature_order: Sequence[str]) -> list[str]:
    """Features that no final candidate came from (the self-check)."""
    covered = {fid for c in candidates for fid in c.matched_feature_ids}
    return [fid for fid in feature_order if fid not in covered]


def _ask_rewrites(
    llm: LLMClient,
    config: Config,
    features: dict[str, Feature],
    queries: dict[str, str],
    feature_ids: list[str],
) -> tuple[Optional[dict[str, str]], list[UsageRecord], str]:
    """Ask the model to rewrite weak queries; retry invalid output once (D10)."""
    listing = "\n".join(
        f"{fid}: {features[fid].text}\n   previous query: {queries[fid]}" for fid in feature_ids
    )
    system = read_prompt("search_rewrite")
    user = Template(read_prompt("search_rewrite_user")).substitute(
        features=wrap_untrusted(listing, _SOURCE), feature_ids=", ".join(feature_ids)
    )
    retry = Template(read_prompt("search_rewrite_retry"))
    usage: list[UsageRecord] = []
    prompt, problem = user, ""
    for attempt in range(1 + config.invalid_output_retries):
        try:
            text, record = llm.complete(AGENT, system, prompt)
        except LLMError as error:
            return None, usage, f"Query rewrite model call failed: {error}"
        usage.append(record)
        try:
            return parse_rewrites(text, feature_ids), usage, ""
        except ValueError as error:
            problem = str(error)
            logger.info("Search: invalid rewrite output on attempt %d: %s", attempt + 1, problem)
            prompt = f"{user}\n\n{retry.substitute(problem=problem)}"
    return None, usage, f"Query rewrite output invalid after retry: {problem}"


def _error(message: str) -> CaseError:
    """A Search error stamped now."""
    return CaseError(agent=AGENT, message=message, timestamp=datetime.now(timezone.utc))


def _failed(state: CaseState, message: str) -> CaseState:
    """Record a Search failure and send the case to the reviewer."""
    logger.warning("Search failed on case %s: %s", state.case_id, message)
    return state.model_copy(
        update={"errors": state.errors + [_error(message)], "status": "needs_review"}
    )


def run(
    state: CaseState,
    *,
    llm: Optional[LLMClient] = None,
    retriever: Optional[Retriever] = None,
    config: Optional[Config] = None,
) -> CaseState:
    """Fill `candidates` and `search_attempts`; early-stop if a feature stays uncovered."""
    config = config or load_config()
    if not state.features:
        return _failed(state, "Search received no features to search for.")
    try:
        retriever = retriever or Retriever.load(config)
    except (FileNotFoundError, IndexMismatchError) as error:
        return _failed(state, f"Search index unavailable: {error}")

    features = {f.feature_id: f for f in state.features}
    order = [f.feature_id for f in state.features]
    queries = {fid: initial_query(features[fid]) for fid in order}
    per_feature: dict[str, list[Candidate]] = {}
    attempts: list[SearchAttempt] = []
    usage: list[UsageRecord] = []
    errors: list[CaseError] = []
    to_search = list(order)
    full_text: list[Candidate] = []
    if full_text_weight(len(order), config.search_full_text_share) > 0:
        full_text = retriever.combined_search(
            state.invention_text, state.cutoff_date, config.top_k
        )

    for attempt in range(1, config.search_max_retries + 2):
        for fid in to_search:
            per_feature[fid] = retriever.combined_search(
                queries[fid], state.cutoff_date, config.top_k
            )
        candidates = fuse_feature_results(per_feature, order, config, full_text)
        uncovered = uncovered_features(candidates, order)
        searched = [f"{fid}: {queries[fid]}" for fid in to_search]
        if attempt == 1 and full_text:
            searched.append(FULL_TEXT_QUERY)
        attempts.append(
            SearchAttempt(
                attempt=attempt,
                queries=searched,
                features_uncovered=uncovered,
            )
        )
        if not uncovered or attempt > config.search_max_retries:
            break
        llm = llm or LLMClient(config)
        rewrites, records, problem = _ask_rewrites(llm, config, features, queries, uncovered)
        usage.extend(records)
        if rewrites is None:
            errors.append(_error(problem))
            break
        queries.update(rewrites)
        to_search = uncovered

    updates: dict[str, Any] = {
        "candidates": candidates,
        "search_attempts": attempts,
        "usage": state.usage + usage,
        "errors": state.errors + errors,
    }
    if uncovered:
        retries_used = len(attempts) - 1
        updates["early_stop"] = EarlyStop(
            triggered=True,
            reason=(
                f"Evidence unclear: no candidate patent for feature(s) "
                f"{', '.join(uncovered)} after {retries_used} query rewrite(s) (D11b)."
            ),
        )
    return state.model_copy(update=updates)
