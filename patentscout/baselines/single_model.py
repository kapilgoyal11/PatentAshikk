"""Single-model baseline. Owner: Kapil.

Proposal section 5.2: "One model given the same tools and asked to do the
whole job." It tests whether multiple agents are needed.

One model works through a capped loop of JSON actions:
- `search`: the same combined search PatentAshikk uses, with the date filter.
- `read_claims`: the claim text of one patent in the collection, which
  PatentAshikk's Comparison agent also reads.
- `check_quote`: the same quote checker PatentAshikk uses.
- `final`: features, up to 20 ranked candidates, feature matches with quotes,
  the likely blocker, and report statements with citations.

Code, not the model, runs every tool, enforces the cutoff, checks every quote
and drops any patent number that is not in the collection or was filed on or
after the cutoff (CLAUDE.md sections 6.2 to 6.4). Each dropped number is
recorded as an error so the evaluation can count it. The final answer is
mapped into the same CaseState fields PatentAshikk fills, so one set of
measures scores both systems.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from string import Template
from typing import Iterator, Literal, Mapping, Optional, Union

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from patentscout.agents.comparison import load_patents
from patentscout.config import Config, load_config
from patentscout.llm import LLMClient, LLMError, read_prompt
from patentscout.safety import wrap_untrusted
from patentscout.state import (
    LIMITATIONS_TEXT,
    Candidate,
    CaseError,
    CaseState,
    Citation,
    Feature,
    FeatureMatch,
    PatentRecord,
    RedTeamFinding,
    Report,
    ReportStatement,
    UsageRecord,
)
from patentscout.tools.quote_checker import check_quote
from patentscout.tools.retrieval import IndexMismatchError, Retriever

logger = logging.getLogger(__name__)

AGENT = "single_model"
_ABSTRACT_CHARS = 300
_CLAIMS_CHARS = 6000


class _Search(BaseModel):
    """Search the collection."""

    action: Literal["search"]
    query: str


class _ReadClaims(BaseModel):
    """Read one patent's claims."""

    action: Literal["read_claims"]
    patent_id: str


class _CheckQuote(BaseModel):
    """Check a quote against one patent's claims."""

    action: Literal["check_quote"]
    patent_id: str
    quote: str


class _FinalFeature(BaseModel):
    """One feature named by the model."""

    feature_id: str
    text: str


class _FinalMatch(BaseModel):
    """One feature-to-patent match named by the model."""

    feature_id: str
    patent_id: str
    verdict: Literal["covered", "partial", "not_covered"]
    quote: Optional[str] = None
    claim_number: Optional[int] = None


class _FinalCitation(BaseModel):
    """One citation in a report statement."""

    patent_id: str
    claim_number: Optional[int] = None
    quote: str = ""


class _FinalStatement(BaseModel):
    """One report statement."""

    text: str
    citations: list[_FinalCitation] = Field(default_factory=list)


class _Final(BaseModel):
    """The model's final answer."""

    action: Literal["final"]
    features: list[_FinalFeature] = Field(default_factory=list)
    candidates: list[str] = Field(default_factory=list)
    matches: list[_FinalMatch] = Field(default_factory=list)
    blocker_patent_id: Optional[str] = None
    blocker_reasoning: str = ""
    report: list[_FinalStatement] = Field(default_factory=list)


_Action = TypeAdapter(
    Union[_Search, _ReadClaims, _CheckQuote, _Final]  # type: ignore[arg-type]
)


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


def parse_action(text: str) -> Union[_Search, _ReadClaims, _CheckQuote, _Final]:
    """Parse the last valid action in the model's answer; raise ValueError if none.

    The last one wins because a model may answer, then write a corrected answer
    (the same rule as Comparison's parser).
    """
    actions = []
    problem = "no JSON object in the answer"
    for value in _json_objects(text):
        try:
            actions.append(_Action.validate_python(value))
        except ValidationError as error:
            problem = f"not a valid action ({type(error).__name__})"
    if not actions:
        raise ValueError(problem)
    return actions[-1]


class _Patents:
    """Reads patents from an injected mapping or from the collection on disk."""

    def __init__(self, config: Config, collection: Optional[Mapping[str, PatentRecord]]):
        """Hold the source; cache what has been read."""
        self.config = config
        self.collection = collection
        self.cache: dict[str, PatentRecord] = {}

    def get_many(self, patent_ids: list[str]) -> dict[str, PatentRecord]:
        """Return the patents that exist, in any order."""
        missing = [pid for pid in patent_ids if pid not in self.cache]
        if missing:
            if self.collection is not None:
                found = {pid: self.collection[pid] for pid in missing if pid in self.collection}
            else:
                found = load_patents(self.config, missing)
            self.cache.update(found)
        return {pid: self.cache[pid] for pid in patent_ids if pid in self.cache}

    def get(self, patent_id: str) -> Optional[PatentRecord]:
        """Return one patent, or None if it is not in the collection."""
        return self.get_many([patent_id]).get(patent_id)


def _clean_id(patent_id: str) -> str:
    """Normalize a patent number the model wrote: no US prefix, commas or spaces."""
    return patent_id.upper().removeprefix("US").replace(",", "").replace(" ", "").strip()


class _Session:
    """One case: the transcript, the tools, usage and errors."""

    def __init__(
        self,
        state: CaseState,
        llm: LLMClient,
        retriever: Retriever,
        patents: _Patents,
        config: Config,
    ):
        """Prepare prompts and empty records."""
        self.state = state
        self.llm = llm
        self.retriever = retriever
        self.patents = patents
        self.config = config
        self.system = read_prompt("single_model")
        self.user = Template(read_prompt("single_model_user"))
        self.last_step = read_prompt("single_model_last_step")
        self.retry = Template(read_prompt("single_model_retry"))
        self.steps: list[str] = []
        self.retrieved: set[str] = set()
        self.usage: list[UsageRecord] = []
        self.errors: list[CaseError] = []

    def error(self, message: str) -> None:
        """Record one error on the case."""
        self.errors.append(
            CaseError(agent=AGENT, message=message, timestamp=datetime.now(timezone.utc))
        )

    def _prompt(self, last: bool) -> str:
        """The user message for the next step."""
        body = self.user.substitute(
            invention=wrap_untrusted(self.state.invention_text, "invention text"),
            cutoff_date=self.state.cutoff_date.isoformat(),
            max_steps=self.config.single_model_max_steps,
            transcript="\n\n".join(self.steps) or "(none yet)",
        )
        return f"{body}\n\n{self.last_step}" if last else body

    def ask(self, last: bool):
        """Get one valid action, retrying invalid output once (D10); None on failure."""
        prompt = self._prompt(last)
        base, problem = prompt, ""
        for _ in range(1 + self.config.invalid_output_retries):
            text, usage = self.llm.complete(
                AGENT, self.system, prompt, max_tokens=self.config.single_model_max_output_tokens
            )
            self.usage.append(usage)
            try:
                action = parse_action(text)
            except ValueError as error:
                problem = str(error)
                prompt = f"{base}\n\n{self.retry.substitute(problem=problem)}"
                continue
            if last and not isinstance(action, _Final):
                problem = "the last action must be the final answer"
                prompt = f"{base}\n\n{self.retry.substitute(problem=problem)}"
                continue
            return action
        self.error(f"Invalid model output after retry: {problem}")
        return None

    def run_tool(self, action: Union[_Search, _ReadClaims, _CheckQuote]) -> str:
        """Run one tool in code and return its result as text."""
        if isinstance(action, _Search):
            return self._search(action.query)
        patent = self.patents.get(_clean_id(action.patent_id))
        if patent is None or patent.filing_date >= self.state.cutoff_date:
            return f"Patent {action.patent_id} is not available in this search."
        if isinstance(action, _ReadClaims):
            claims = "\n".join(f"{c.number}. {c.text}" for c in patent.claims)
            return wrap_untrusted(claims[:_CLAIMS_CHARS], f"patent {patent.patent_id} claims")
        result = check_quote(action.quote, patent)
        if result.found:
            return f"Found word for word in claim {result.claim_number} of {patent.patent_id}."
        return f"Not found in the claims of {patent.patent_id}."

    def _search(self, query: str) -> str:
        """Run combined search with the date filter; list the results."""
        hits = self.retriever.combined_search(query, self.state.cutoff_date, self.config.top_k)
        if not hits:
            return "No patents found."
        records = self.patents.get_many([c.patent_id for c in hits])
        self.retrieved.update(records)
        lines = []
        for hit in hits:
            patent = records.get(hit.patent_id)
            if patent is None:
                continue
            lines.append(
                f"{hit.rank}. {patent.patent_id} (filed {patent.filing_date.isoformat()}): "
                f"{patent.title}. {patent.abstract[:_ABSTRACT_CHARS]}"
            )
        return wrap_untrusted("\n".join(lines), "search results")


def _valid_id(session: _Session, raw: str, cutoff: date, where: str) -> Optional[str]:
    """Return the cleaned id if it is a real patent filed before the cutoff, else record why not."""
    patent_id = _clean_id(raw)
    patent = session.patents.get(patent_id)
    if patent is None:
        session.error(f"{where}: {raw} is not in the collection (rule 6.4); dropped.")
        return None
    if patent.filing_date >= cutoff:
        session.error(f"{where}: {raw} was filed on or after the cutoff (rule 6.2); dropped.")
        return None
    if patent_id not in session.retrieved:
        session.error(f"{where}: {patent_id} was named without being returned by a search.")
    return patent_id


def _to_state(session: _Session, final: _Final) -> dict:
    """Map the final answer into CaseState fields, checking everything in code."""
    cutoff = session.state.cutoff_date
    features = [Feature(feature_id=f.feature_id, text=f.text) for f in final.features]
    candidates: list[Candidate] = []
    for raw in final.candidates:
        pid = _valid_id(session, raw, cutoff, "candidate")
        if pid and pid not in {c.patent_id for c in candidates} and len(candidates) < session.config.top_k:
            rank = len(candidates) + 1
            candidates.append(Candidate(patent_id=pid, rank=rank, score=1.0 / rank, method="combined"))
    matches = []
    for m in final.matches:
        pid = _valid_id(session, m.patent_id, cutoff, "match")
        if pid is None:
            continue
        patent = session.patents.get(pid)
        verified = bool(m.quote) and patent is not None and check_quote(m.quote or "", patent).found
        matches.append(
            FeatureMatch(
                feature_id=m.feature_id,
                patent_id=pid,
                verdict=m.verdict,
                quote=m.quote,
                claim_number=m.claim_number,
                quote_verified=verified,
            )
        )
    blocker = (
        _valid_id(session, final.blocker_patent_id, cutoff, "blocker")
        if final.blocker_patent_id
        else None
    )
    covered = {m.feature_id for m in matches if m.patent_id == blocker and m.verdict == "covered" and m.quote_verified}
    statements = [
        ReportStatement(
            text=s.text,
            citations=[
                Citation(patent_id=_clean_id(c.patent_id), claim_number=c.claim_number, quote=c.quote)
                for c in s.citations
            ],
        )
        for s in final.report
    ]
    return {
        "features": features,
        "candidates": candidates,
        "matches": matches,
        "red_team": RedTeamFinding(
            blocker_patent_id=blocker,
            reasoning=final.blocker_reasoning,
            covers_all_features=bool(features) and covered == {f.feature_id for f in features},
        ),
        "report": Report(statements=statements, limitations=LIMITATIONS_TEXT, status="draft"),
    }


def run(
    state: CaseState,
    *,
    llm: Optional[LLMClient] = None,
    retriever: Optional[Retriever] = None,
    collection: Optional[Mapping[str, PatentRecord]] = None,
    config: Optional[Config] = None,
) -> CaseState:
    """Let one model do the whole job with the tools; return the filled CaseState."""
    config = config or load_config()
    try:
        retriever = retriever or Retriever.load(config)
    except (FileNotFoundError, IndexMismatchError) as error:
        failure = CaseError(
            agent=AGENT, message=f"Search index unavailable: {error}", timestamp=datetime.now(timezone.utc)
        )
        return state.model_copy(update={"errors": state.errors + [failure], "status": "needs_review"})
    session = _Session(state, llm or LLMClient(config), retriever, _Patents(config, collection), config)
    final: Optional[_Final] = None
    try:
        for step in range(1, config.single_model_max_steps + 1):
            action = session.ask(last=step == config.single_model_max_steps)
            if action is None:
                break
            if isinstance(action, _Final):
                final = action
                break
            result = session.run_tool(action)
            session.steps.append(f"Step {step}: {action.model_dump_json()}\nResult:\n{result}")
    except LLMError as error:
        session.error(f"Model call failed: {error}")
    except FileNotFoundError as error:
        session.error(f"Collection unavailable: {error}")

    updates: dict = {"usage": state.usage + session.usage}
    if final is None:
        if not session.errors:
            session.error("No final answer within the step limit.")
        updates["status"] = "needs_review"
    else:
        updates.update(_to_state(session, final))
    updates["errors"] = state.errors + session.errors
    logger.info(
        "Single model on %s: %d steps, final=%s, %d errors",
        state.case_id,
        len(session.steps),
        final is not None,
        len(session.errors),
    )
    return state.model_copy(update=updates)
