"""Red Team agent. Owner: Karan.

Proposal section 5.1: from the comparison table, pick the single patent most
likely to block the idea and say why. It may request one extra targeted search
(D10), and it sets the early stop when one patent has a verified quote for
every feature (D11a).

What runs in code, never in the model (CLAUDE.md section 6.1):
- Choosing the blocker. Patents are ranked by how many features have a
  "covered" verdict with a verified quote, then by "partial" verdicts with a
  verified quote, then by search rank. Unverified quotes never count (rule 6.3).
- `covers_all_features` and the early stop (D11a).
- Checking the model's text. The reasoning is rejected if it contains quotation
  marks, a patent number other than the chosen patent's, or legal-opinion wording
  (rules 6.3, 6.4, 6.5). The model is asked again once (D10); after that the
  agent records an error and writes a plain reasoning from the table instead.

What the model does: explains the pick in plain English and may ask for one
extra search for the gap features. Evidence and features are untrusted and go
through `patentscout.safety` (rule 6.7).

The extra search runs `Retriever.combined_search` once, with the date filter,
compares the new patents with the Comparison agent, and adds the new
candidates and matches to the case. This is the one place this agent writes
fields other than `red_team`, because the new blocker needs its verified quotes
in `matches` for the Report Writer.

Model calls are bounded: at most (1 + invalid_output_retries) per phase, and
two phases when the extra search runs, so 4 with the D10 limits.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from string import Template
from typing import Mapping, NamedTuple, Optional, Sequence

from pydantic import BaseModel, ValidationError

from patentscout.agents import comparison
from patentscout.config import Config, load_config
from patentscout.llm import LLMClient, LLMError, read_prompt
from patentscout.safety import wrap_untrusted
from patentscout.state import (
    Candidate,
    CaseError,
    CaseState,
    EarlyStop,
    FeatureMatch,
    PatentRecord,
    RedTeamFinding,
    UsageRecord,
)
from patentscout.tools.retrieval import IndexMismatchError, Retriever

logger = logging.getLogger(__name__)

AGENT = "red_team"

_QUOTE_MARKS = re.compile(r'["“”]')
_PATENT_LIKE = re.compile(r"\b(?:[A-Z]{2,4}\d{4,}|\d{5,})\b")
_DIGIT_COMMAS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_US_PREFIX = "US"
_LEGAL_WORDS = re.compile(
    r"patentab|infring|legal advice|legal opinion|freedom to operate", re.IGNORECASE
)

NO_EVIDENCE_TEXT = (
    "No compared patent has a verified claim quote for any feature, so no "
    "patent can be named as the likely blocker."
)


class PatentScore(NamedTuple):
    """How much verified claim support one patent has."""

    patent_id: str
    covered: tuple[str, ...]
    partial: tuple[str, ...]
    rank: int


class _ExtraSearch(BaseModel):
    """The model's request for one extra targeted search."""

    feature_ids: list[str]
    query: str


class _Answer(BaseModel):
    """The model's whole answer."""

    reasoning: str
    extra_search: Optional[_ExtraSearch] = None


def rank_patents(
    matches: Sequence[FeatureMatch], candidates: Sequence[Candidate]
) -> list[PatentScore]:
    """Rank patents by verified covered features, then verified partial, then search rank."""
    rank = {c.patent_id: c.rank for c in candidates}
    covered: dict[str, list[str]] = {}
    partial: dict[str, list[str]] = {}
    for match in matches:
        if not (match.quote_verified and match.quote):
            continue
        if match.verdict == "covered":
            covered.setdefault(match.patent_id, []).append(match.feature_id)
        elif match.verdict == "partial":
            partial.setdefault(match.patent_id, []).append(match.feature_id)
    scores = [
        PatentScore(
            patent_id,
            tuple(sorted(set(covered.get(patent_id, [])))),
            tuple(sorted(set(partial.get(patent_id, [])))),
            rank.get(patent_id, len(rank) + 1),
        )
        for patent_id in sorted(set(covered) | set(partial))
    ]
    return sorted(
        scores, key=lambda s: (-len(s.covered), -len(s.partial), s.rank, s.patent_id)
    )


def covers_all(score: PatentScore, feature_ids: Sequence[str]) -> bool:
    """Return whether the patent has a verified covered quote for every feature (D11a)."""
    return bool(feature_ids) and set(score.covered) == set(feature_ids)


def gap_features(score: PatentScore, feature_ids: Sequence[str]) -> list[str]:
    """Features the patent does not have a verified covered quote for."""
    return [fid for fid in feature_ids if fid not in score.covered]


def _other_numbers(reasoning: str, allowed_ids: set[str]) -> list[str]:
    """Patent-like numbers in the text that are not an allowed id, with or without a US prefix or commas."""
    compact = _DIGIT_COMMAS.sub("", reasoning)
    found = set(_PATENT_LIKE.findall(compact))
    return sorted(n for n in found if n not in allowed_ids and n.removeprefix(_US_PREFIX) not in allowed_ids)


def parse_answer(text: str, allowed_ids: set[str]) -> _Answer:
    """Parse and check the model's JSON; raise ValueError if it breaks a rule."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the answer")
    try:
        answer = _Answer.model_validate_json(text[start : end + 1])
    except ValidationError as error:
        raise ValueError(f"not in the required JSON form ({error.error_count()} problems)") from error
    reasoning = answer.reasoning.strip()
    if not reasoning:
        raise ValueError("the reasoning is empty")
    if _QUOTE_MARKS.search(reasoning):
        raise ValueError("the reasoning contains quotation marks or quoted text")
    if _LEGAL_WORDS.search(reasoning):
        raise ValueError("the reasoning gives a legal opinion")
    other = _other_numbers(reasoning, allowed_ids)
    if other:
        raise ValueError(
            f"the reasoning mentions numbers other than the chosen patent: {', '.join(other)}"
        )
    return answer.model_copy(update={"reasoning": reasoning})


def fallback_reasoning(score: PatentScore, feature_ids: Sequence[str]) -> str:
    """Plain reasoning built from the table alone, used when the model's text is unusable."""
    parts = [
        f"Patent {score.patent_id} has the most verified claim support among the "
        "compared patents."
    ]
    if score.covered:
        parts.append(f"Its claims cover {', '.join(score.covered)}.")
    if score.partial:
        parts.append(f"They partly cover {', '.join(score.partial)}.")
    gaps = gap_features(score, feature_ids)
    if gaps:
        parts.append(f"Not fully covered: {', '.join(gaps)}.")
    parts.append("This explanation was written from the comparison table, not by the model.")
    return " ".join(parts)


def _error(message: str) -> CaseError:
    """A Red Team error stamped now."""
    return CaseError(agent=AGENT, message=message, timestamp=datetime.now(timezone.utc))


class _RedTeam:
    """Runs the model calls and the extra search for one case."""

    def __init__(self, llm: LLMClient, config: Config):
        """Load the prompts and start empty usage and error lists."""
        self.llm = llm
        self.config = config
        self.system = read_prompt("red_team")
        self.user_template = Template(read_prompt("red_team_user"))
        self.retry_template = Template(read_prompt("red_team_retry"))
        self.usage: list[UsageRecord] = []
        self.errors: list[CaseError] = []

    def explain(
        self, state: CaseState, scores: list[PatentScore], allow_extra: bool
    ) -> Optional[_Answer]:
        """Ask the model to explain the pick; None after an invalid retry (error recorded)."""
        user = self._user_prompt(state, scores, allow_extra)
        allowed = {scores[0].patent_id}
        prompt, problem = user, ""
        attempts = 1 + self.config.invalid_output_retries
        for _ in range(attempts):
            text, usage = self.llm.complete(AGENT, self.system, prompt)
            self.usage.append(usage)
            try:
                return parse_answer(text, allowed)
            except ValueError as error:
                problem = str(error)
                logger.info("Red Team: invalid output: %s", problem)
                prompt = f"{user}\n\n{self.retry_template.substitute(problem=problem)}"
        self.errors.append(
            _error(
                f"Invalid model output after {attempts} attempts ({problem}); "
                "reasoning written from the table instead."
            )
        )
        return None

    def _user_prompt(
        self, state: CaseState, scores: list[PatentScore], allow_extra: bool
    ) -> str:
        """Build the user message from the case; features and quotes are fenced as untrusted."""
        blocker = scores[0]
        feature_ids = [f.feature_id for f in state.features]
        features = wrap_untrusted(
            "\n".join(f"{f.feature_id}: {f.text}" for f in state.features),
            "invention features",
        )
        evidence = wrap_untrusted(
            self._evidence_rows(state, blocker.patent_id),
            f"patent {blocker.patent_id} evidence",
        )
        ranking = "\n".join(
            f"{s.patent_id}: covers {len(s.covered)}, partly covers {len(s.partial)} "
            f"of {len(feature_ids)} features"
            for s in scores
        )
        gaps = gap_features(blocker, feature_ids)
        note = (
            "An extra targeted search is allowed once, for the gap features."
            if allow_extra
            else "No extra search is allowed. Set extra_search to null."
        )
        return self.user_template.substitute(
            blocker_id=blocker.patent_id,
            features=features,
            evidence=evidence,
            ranking=ranking,
            gap_ids=", ".join(gaps) or "none",
            extra_note=note,
        )

    @staticmethod
    def _evidence_rows(state: CaseState, patent_id: str) -> str:
        """One line per feature for this patent; only verified quotes are shown."""
        by_feature = {m.feature_id: m for m in state.matches if m.patent_id == patent_id}
        lines = []
        for feature in state.features:
            match = by_feature.get(feature.feature_id)
            if match and match.quote_verified and match.quote:
                claim = f"claim {match.claim_number}" if match.claim_number else "claim"
                lines.append(f"{feature.feature_id} | {match.verdict} | {claim} | {match.quote}")
            else:
                verdict = match.verdict if match else "not compared"
                lines.append(f"{feature.feature_id} | {verdict} | no verified quote")
        return "\n".join(lines)

    def extra_search(
        self,
        state: CaseState,
        request: _ExtraSearch,
        retriever: Optional[Retriever],
        collection: Optional[Mapping[str, PatentRecord]],
    ) -> Optional[CaseState]:
        """Run the one extra search; return the case with new candidates and matches, or None."""
        try:
            retriever = retriever or Retriever.load(self.config)
        except (FileNotFoundError, IndexMismatchError) as error:
            self.errors.append(_error(f"Extra search skipped, index unavailable: {error}"))
            return None
        seen = {c.patent_id for c in state.candidates}
        found = [
            c
            for c in retriever.combined_search(request.query, state.cutoff_date, self.config.top_k)
            if c.patent_id not in seen
        ]
        if not found:
            return state
        offset = len(state.candidates)
        added = [
            Candidate(
                patent_id=c.patent_id,
                rank=offset + position,
                score=c.score,
                matched_feature_ids=list(request.feature_ids),
                method=c.method,
            )
            for position, c in enumerate(found, start=1)
        ]
        probe = state.model_copy(
            update={
                "candidates": [c.model_copy(update={"rank": i}) for i, c in enumerate(added, start=1)],
                "matches": [],
                "usage": [],
                "errors": [],
            }
        )
        compared = comparison.run(probe, llm=self.llm, collection=collection, config=self.config)
        self.usage.extend(compared.usage)
        self.errors.extend(compared.errors)
        return state.model_copy(
            update={
                "candidates": state.candidates + added,
                "matches": state.matches + compared.matches,
            }
        )


def _valid_request(
    answer: Optional[_Answer], blocker: PatentScore, feature_ids: Sequence[str]
) -> Optional[_ExtraSearch]:
    """Keep the model's extra-search request only if it targets real gap features."""
    if answer is None or answer.extra_search is None:
        return None
    gaps = set(gap_features(blocker, feature_ids))
    wanted = [fid for fid in answer.extra_search.feature_ids if fid in gaps]
    query = answer.extra_search.query.strip()
    if not wanted or not query:
        logger.info("Red Team: ignored an extra search request that did not fit the gaps")
        return None
    return _ExtraSearch(feature_ids=wanted, query=query)


def run(
    state: CaseState,
    *,
    llm: Optional[LLMClient] = None,
    retriever: Optional[Retriever] = None,
    collection: Optional[Mapping[str, PatentRecord]] = None,
    config: Optional[Config] = None,
) -> CaseState:
    """Fill `red_team` with the likely blocker and why; set the early stop if one patent covers all."""
    config = config or load_config()
    feature_ids = [f.feature_id for f in state.features]
    scores = rank_patents(state.matches, state.candidates)
    if not feature_ids or not scores:
        return state.model_copy(update={"red_team": RedTeamFinding(reasoning=NO_EVIDENCE_TEXT)})

    team = _RedTeam(llm or LLMClient(config), config)
    working, extra_used, model_failed = state, False, False
    answer: Optional[_Answer] = None
    try:
        allow_extra = config.red_team_extra_searches >= 1 and bool(gap_features(scores[0], feature_ids))
        answer = team.explain(working, scores, allow_extra)
        request = _valid_request(answer, scores[0], feature_ids) if allow_extra else None
        if request is not None:
            extended = team.extra_search(working, request, retriever, collection)
            if extended is not None:
                extra_used, working = True, extended
                scores = rank_patents(working.matches, working.candidates)
                answer = team.explain(working, scores, allow_extra=False)
    except LLMError as error:
        team.errors.append(_error(f"Model call failed: {error}. Case sent to the reviewer."))
        model_failed = True
        answer = None

    blocker = scores[0]
    everything = covers_all(blocker, feature_ids)
    finding = RedTeamFinding(
        blocker_patent_id=blocker.patent_id,
        reasoning=answer.reasoning if answer else fallback_reasoning(blocker, feature_ids),
        covers_all_features=everything,
        extra_search_used=extra_used,
    )
    updates: dict = {
        "red_team": finding,
        "candidates": working.candidates,
        "matches": working.matches,
        "usage": state.usage + team.usage,
        "errors": state.errors + team.errors,
    }
    if model_failed:
        updates["status"] = "needs_review"
    if everything:
        updates["early_stop"] = EarlyStop(
            triggered=True,
            reason=(
                f"Patent {blocker.patent_id} has a verified claim quote for every "
                "feature, so the case goes straight to the reviewer (D11a)."
            ),
        )
    logger.info(
        "Red Team on %s: blocker %s, covers all %s, extra search %s",
        state.case_id,
        blocker.patent_id,
        everything,
        extra_used,
    )
    return state.model_copy(update=updates)
