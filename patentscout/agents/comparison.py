"""Comparison agent. Owner: Hamdan.

Proposal section 5.1: for the features and the top candidates, build the
table of which features each patent covers, with quoted claim text.

How it works, per candidate patent (top `config.top_k`, by search rank):
1. One model call compares every feature with that patent's claims and
   returns a verdict and a quote per feature (prompts/comparison*.md).
2. Every quote goes through `tools.quote_checker` (code, not the model).
3. Features whose quote failed are sent back once (D10, `quote_reask_limit`).
4. A quote that still fails is dropped and the match becomes `not_verified`
   with no quote text, so an unverified quote is never shown (rule 6.3).
Model output that does not parse is retried once, then recorded as an error
(D10, `invalid_output_retries`). Features and claims are untrusted and go
through `patentscout.safety` (rule 6.7). When more than half of the offered
quotes fail, the case stops early for the reviewer (D11b).

Model calls are bounded: one per candidate when the answers are clean; at
most (1 + invalid_output_retries) * (1 + quote_reask_limit) per candidate,
which is 4 with the D10 limits, so 80 for 20 candidates.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from string import Template
from typing import Iterator, Literal, Mapping, Optional, Sequence

import pyarrow.parquet as pq
from pydantic import BaseModel

from patentscout.config import Config, load_config
from patentscout.llm import LLMClient, LLMError, read_prompt
from patentscout.safety import wrap_untrusted
from patentscout.state import (
    CaseError,
    CaseState,
    EarlyStop,
    Feature,
    FeatureMatch,
    PatentRecord,
    UsageRecord,
)
from patentscout.tools.quote_checker import check_quote, normalize

logger = logging.getLogger(__name__)

AGENT = "comparison"
COLLECTION_FILE = "collection.parquet"


class _ModelMatch(BaseModel):
    """One feature verdict as the model returns it."""

    feature_id: str
    verdict: Literal["covered", "partial", "not_covered"]
    quote: Optional[str] = None


class _ModelAnswer(BaseModel):
    """The model's whole answer for one patent."""

    matches: list[_ModelMatch]


def _json_objects(text: str) -> Iterator[object]:
    """Yield each JSON value that starts at a top-level '{' in the text, in order."""
    decoder = json.JSONDecoder()
    index = text.find("{")
    while index != -1:
        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            index = text.find("{", index + 1)
            continue
        yield value
        index = text.find("{", end)


def _check_answer(value: object, expected_ids: Sequence[str]) -> dict[str, _ModelMatch]:
    """Validate one JSON value as an answer covering exactly `expected_ids`."""
    answer = _ModelAnswer.model_validate(value)
    ids = [match.feature_id for match in answer.matches]
    if len(ids) != len(set(ids)) or set(ids) != set(expected_ids):
        raise ValueError(f"expected features {sorted(expected_ids)}, got {ids}")
    return {match.feature_id: match for match in answer.matches}


def _valid_answers(
    text: str, expected_ids: Sequence[str]
) -> tuple[list[dict[str, _ModelMatch]], str]:
    """Return every valid answer in the text, in order, and the last problem seen."""
    valid: list[dict[str, _ModelMatch]] = []
    problem = "no JSON object in model output"
    for value in _json_objects(text):
        try:
            valid.append(_check_answer(value, expected_ids))
        except ValueError as error:
            problem = str(error)
    return valid, problem


def parse_answer(text: str, expected_ids: Sequence[str]) -> dict[str, _ModelMatch]:
    """Parse the model's answer from its last valid JSON object; raise ValueError if none.

    The last one wins because a model may answer, then write a corrected answer.
    If none is valid, the text is tried once more with one closing brace added,
    because a model may leave off the final "}"; that answer must still fully validate.
    """
    valid, problem = _valid_answers(text, expected_ids)
    if not valid:
        valid, _ = _valid_answers(text + "}", expected_ids)
        if valid:
            logger.info("Comparison answer was missing its final brace; repaired")
    if not valid:
        raise ValueError(problem)
    return valid[-1]


def _quote_ok(match: _ModelMatch, patent: PatentRecord) -> bool:
    """Return whether a verdict needs no re-ask: not_covered, or a verified quote."""
    if match.verdict == "not_covered":
        return True
    return bool(match.quote) and check_quote(match.quote, patent).found


def _to_feature_match(
    feature_id: str, match: _ModelMatch, patent: PatentRecord
) -> FeatureMatch:
    """Turn a model verdict into a FeatureMatch, dropping any quote that fails."""
    if match.verdict == "not_covered":
        return FeatureMatch(
            feature_id=feature_id, patent_id=patent.patent_id, verdict="not_covered"
        )
    result = check_quote(match.quote or "", patent)
    if not result.found:
        return FeatureMatch(
            feature_id=feature_id, patent_id=patent.patent_id, verdict="not_verified"
        )
    return FeatureMatch(
        feature_id=feature_id,
        patent_id=patent.patent_id,
        verdict=match.verdict,
        quote=normalize(match.quote or ""),
        claim_number=result.claim_number,
        quote_verified=True,
    )


class _Comparer:
    """Compares one case's features with each candidate, keeping usage and errors."""

    def __init__(self, llm: LLMClient, config: Config, features: list[Feature]):
        """Load the prompts and start empty usage, error and quote counters."""
        self.llm = llm
        self.config = config
        self.features = features
        self.system = read_prompt("comparison")
        self.user_template = Template(read_prompt("comparison_user"))
        self.reask_template = Template(read_prompt("comparison_reask"))
        self.usage: list[UsageRecord] = []
        self.errors: list[CaseError] = []
        self.quotes_offered = 0
        self.quotes_failed = 0

    def record_error(self, message: str) -> None:
        """Record an error on the case and log it."""
        logger.warning("Comparison: %s", message)
        self.errors.append(
            CaseError(
                agent=AGENT, message=message, timestamp=datetime.now(timezone.utc)
            )
        )

    def compare(self, patent: PatentRecord) -> list[FeatureMatch]:
        """Return one FeatureMatch per feature for this patent; raises LLMError."""
        all_ids = [feature.feature_id for feature in self.features]
        answers = self._ask(self._first_prompt(patent), all_ids, patent.patent_id)
        if answers is None:
            return []
        self.quotes_offered += sum(m.verdict != "not_covered" for m in answers.values())
        for _ in range(self.config.quote_reask_limit):
            failed = [fid for fid in all_ids if not _quote_ok(answers[fid], patent)]
            if not failed:
                break
            retry = self._ask(
                self._reask_prompt(patent, failed, answers), failed, patent.patent_id
            )
            if retry is None:
                break
            answers.update(retry)
        matches = [_to_feature_match(fid, answers[fid], patent) for fid in all_ids]
        self.quotes_failed += sum(m.verdict == "not_verified" for m in matches)
        return matches

    def _ask(
        self, user: str, expected_ids: list[str], patent_id: str
    ) -> Optional[dict[str, _ModelMatch]]:
        """Call the model, retrying invalid output once; None after that (error recorded)."""
        attempts = 1 + self.config.invalid_output_retries
        last_problem = ""
        for _ in range(attempts):
            text, usage = self.llm.complete(AGENT, self.system, user)
            self.usage.append(usage)
            try:
                return parse_answer(text, expected_ids)
            except ValueError as error:
                last_problem = str(error)
                logger.warning("Invalid comparison output for %s: %s", patent_id, error)
        self.record_error(
            f"Invalid model output for patent {patent_id} after {attempts} "
            f"attempts ({last_problem}); patent left out of the table."
        )
        return None

    def _features_block(self, feature_ids: Sequence[str]) -> str:
        """Return the chosen features as untrusted text for a prompt."""
        lines = [
            f"{f.feature_id}: {f.text}"
            for f in self.features
            if f.feature_id in feature_ids
        ]
        return wrap_untrusted("\n".join(lines), "invention features")

    @staticmethod
    def _claims_block(patent: PatentRecord) -> str:
        """Return the patent's claims as untrusted text for a prompt."""
        lines = [f"Claim {claim.number}: {claim.text}" for claim in patent.claims]
        return wrap_untrusted("\n".join(lines), f"patent {patent.patent_id} claims")

    def _first_prompt(self, patent: PatentRecord) -> str:
        """Build the user message comparing every feature with this patent."""
        ids = [feature.feature_id for feature in self.features]
        return self.user_template.substitute(
            patent_id=patent.patent_id,
            features=self._features_block(ids),
            claims=self._claims_block(patent),
            feature_ids=", ".join(ids),
        )

    def _reask_prompt(
        self,
        patent: PatentRecord,
        failed: list[str],
        answers: Mapping[str, _ModelMatch],
    ) -> str:
        """Build the one re-ask message for the features whose quote failed."""
        rejected = "\n".join(
            f"{fid}: {answers[fid].quote or '(no quote given)'}" for fid in failed
        )
        return self.reask_template.substitute(
            patent_id=patent.patent_id,
            rejected=wrap_untrusted(rejected, "previous answer"),
            features=self._features_block(failed),
            claims=self._claims_block(patent),
            feature_ids=", ".join(failed),
        )

    def early_stop(self) -> Optional[EarlyStop]:
        """Return the D11b early stop when too many offered quotes failed, else None."""
        if self.quotes_offered == 0:
            return None
        share = self.quotes_failed / self.quotes_offered
        if share <= self.config.quote_fail_threshold:
            return None
        return EarlyStop(
            triggered=True,
            reason=(
                f"Evidence unclear: {self.quotes_failed} of {self.quotes_offered} "
                "quoted claim passages could not be found in the patents' claim "
                "text, so the comparison table is not reliable. Please check the "
                "candidates by hand (D11b)."
            ),
        )


def load_patents(config: Config, patent_ids: Sequence[str]) -> dict[str, PatentRecord]:
    """Read only the given patents from DATA_DIR/collection.parquet."""
    if not patent_ids:
        return {}
    path = config.data_dir / COLLECTION_FILE
    if not path.exists():
        raise FileNotFoundError(
            f"Collection not found at {path}. Build it with scripts/build_collection.py."
        )
    table = pq.read_table(path, filters=[("patent_id", "in", list(patent_ids))])
    return {
        row["patent_id"]: PatentRecord.model_validate(row) for row in table.to_pylist()
    }


def run(
    state: CaseState,
    *,
    llm: Optional[LLMClient] = None,
    collection: Optional[Mapping[str, PatentRecord]] = None,
    config: Optional[Config] = None,
) -> CaseState:
    """Fill `matches` with the verified feature-by-patent table for the top candidates."""
    config = config or load_config()
    candidates = sorted(state.candidates, key=lambda c: c.rank)[: config.top_k]
    if not state.features or not candidates:
        return state
    llm = llm or LLMClient(config)
    if collection is None:
        collection = load_patents(config, [c.patent_id for c in candidates])

    comparer = _Comparer(llm, config, state.features)
    matches: list[FeatureMatch] = []
    model_failed = False
    for candidate in candidates:
        patent = collection.get(candidate.patent_id)
        if patent is None:
            comparer.record_error(
                f"Candidate {candidate.patent_id} is not in the collection; left out."
            )
            continue
        try:
            matches.extend(comparer.compare(patent))
        except LLMError as error:
            comparer.record_error(
                f"Model call failed on patent {candidate.patent_id}: {error}. "
                "Comparison stopped; case sent to the reviewer."
            )
            model_failed = True
            break

    logger.info(
        "Comparison on %s: %d matches, %d model calls",
        state.case_id,
        len(matches),
        len(comparer.usage),
    )
    updates: dict = {
        "matches": matches,
        "usage": state.usage + comparer.usage,
        "errors": state.errors + comparer.errors,
    }
    if model_failed:
        updates["status"] = "needs_review"
    stop = comparer.early_stop()
    if stop is not None:
        updates["early_stop"] = stop
    return state.model_copy(update=updates)


def _cell(text: str) -> str:
    """Make text safe for one markdown table cell."""
    return " ".join(text.split()).replace("|", "\\|")


def render_table(state: CaseState) -> str:
    """Render the comparison table as markdown; only verified quotes are shown."""
    if not state.matches:
        return "_No comparison results._"
    rank = {c.patent_id: c.rank for c in state.candidates}
    feature_pos = {f.feature_id: i for i, f in enumerate(state.features)}
    rows = sorted(
        state.matches,
        key=lambda m: (
            rank.get(m.patent_id, len(rank) + 1),
            m.patent_id,
            feature_pos.get(m.feature_id, 0),
        ),
    )
    lines = ["Features:"]
    lines += [f"- {f.feature_id}: {_cell(f.text)}" for f in state.features]
    lines += [
        "",
        "| Patent | Feature | Verdict | Claim | Quoted claim text |",
        "|---|---|---|---|---|",
    ]
    for match in rows:
        shown = match.quote_verified and bool(match.quote)
        claim = str(match.claim_number) if shown and match.claim_number else "-"
        quote = f'"{_cell(match.quote or "")}"' if shown else "-"
        verdict = match.verdict.replace("_", " ")
        lines.append(
            f"| {match.patent_id} | {match.feature_id} | {verdict} | {claim} | {quote} |"
        )
    return "\n".join(lines)
