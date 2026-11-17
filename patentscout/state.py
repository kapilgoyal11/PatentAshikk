"""Data contracts for every agent (CLAUDE.md section 5). Owner: Kapil.

This file is the single source of truth once the foundation is merged.
Agents read and write only these models. A change here is a contract
change: only Kapil makes it, in its own pull request, after telling the team.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

CaseStatus = Literal["in_progress", "awaiting_review", "needs_review", "complete"]
Verdict = Literal["covered", "partial", "not_covered", "not_verified"]
SearchMethod = Literal["keyword", "semantic", "combined"]


class Claim(BaseModel):
    """One claim of a patent: its number and full text."""

    number: int
    text: str


class PatentRecord(BaseModel):
    """One patent in the collection."""

    patent_id: str
    title: str
    abstract: str
    claims: list[Claim] = Field(default_factory=list)
    filing_date: date
    grant_date: date
    cpc_codes: list[str] = Field(default_factory=list)


class Feature(BaseModel):
    """One key feature of the invention, with its search terms."""

    feature_id: str  # F1, F2, ...
    text: str
    search_terms: list[str] = Field(default_factory=list)


class Candidate(BaseModel):
    """One candidate patent returned by search."""

    patent_id: str
    rank: int
    score: float
    matched_feature_ids: list[str] = Field(default_factory=list)
    method: SearchMethod


class SearchAttempt(BaseModel):
    """One search pass: which queries ran and which features stayed uncovered."""

    attempt: int
    queries: list[str] = Field(default_factory=list)
    features_uncovered: list[str] = Field(default_factory=list)


class FeatureMatch(BaseModel):
    """Whether one patent covers one feature, with the supporting quote."""

    feature_id: str
    patent_id: str
    verdict: Verdict
    quote: Optional[str] = None
    claim_number: Optional[int] = None
    quote_verified: bool = False


class RedTeamFinding(BaseModel):
    """The single patent most likely to block the idea, and why."""

    blocker_patent_id: Optional[str] = None
    reasoning: str = ""
    covers_all_features: bool = False
    extra_search_used: bool = False


class Citation(BaseModel):
    """One citation backing a report statement."""

    patent_id: str
    claim_number: Optional[int] = None
    quote: str = ""


class ReportStatement(BaseModel):
    """One statement of the novelty report, with its citations."""

    text: str
    citations: list[Citation] = Field(default_factory=list)


class Report(BaseModel):
    """The draft novelty report the reviewer approves or overrides."""

    statements: list[ReportStatement] = Field(default_factory=list)
    limitations: str = ""
    status: Literal["draft", "approved", "overridden"] = "draft"


class EarlyStop(BaseModel):
    """Whether the case went straight to the reviewer, and why."""

    triggered: bool = False
    reason: str = ""


class ReviewDecision(BaseModel):
    """The human reviewer's decision on a case."""

    reviewer: str
    decision: Literal["approve", "override"]
    notes: str = ""
    timestamp: datetime


class UsageRecord(BaseModel):
    """Tokens, cost and wall time for one model call."""

    agent: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0
    seconds: float = 0.0


class CaseError(BaseModel):
    """One recorded error: which agent failed and how."""

    agent: str
    message: str
    timestamp: datetime


class CaseState(BaseModel):
    """Everything known about one case as it moves through the pipeline."""

    case_id: str
    invention_text: str
    cutoff_date: date
    features: list[Feature] = Field(default_factory=list)
    candidates: list[Candidate] = Field(default_factory=list)
    search_attempts: list[SearchAttempt] = Field(default_factory=list)
    matches: list[FeatureMatch] = Field(default_factory=list)
    red_team: Optional[RedTeamFinding] = None
    report: Optional[Report] = None
    early_stop: EarlyStop = Field(default_factory=EarlyStop)
    review: Optional[ReviewDecision] = None
    errors: list[CaseError] = Field(default_factory=list)
    usage: list[UsageRecord] = Field(default_factory=list)
    status: CaseStatus = "in_progress"


# The fixed limitations text every report carries (CLAUDE.md section 6.6).
LIMITATIONS_TEXT = (
    "Missing results do not prove novelty. This search covers U.S. English "
    "patents only; it includes no foreign patents and no research papers. "
    "This report is a draft for a human reviewer and is not a legal opinion."
)
