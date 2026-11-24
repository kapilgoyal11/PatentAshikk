"""Report Writer agent. Owner: Siddharth.

Proposal section 5.1: take the features, candidates, comparison table and Red
Team finding, and draft a short novelty report with a citation for every
statement. The report stays a draft until a human reviewer approves it.

How it works:
1. Code builds the evidence list: every comparison match with a verified
   quote, labeled E1, E2, ... and ordered by the Red Team's ranking. Nothing
   else can be cited, so the model cannot invent a patent or a quote.
2. One model call drafts the statements. The model cites evidence labels only;
   code turns each label into a real Citation (patent, claim, quote).
3. Code checks every statement (CLAUDE.md section 6):
   - it cites at least one known evidence label;
   - every citation passes Karan's citation checker and traces back to a
     verified quote (rules 6.3, 6.4);
   - its text names no patent number it does not cite (rule 6.4);
   - its text has no quotation marks, because quotes live in citations only;
   - its text gives no legal opinion, using `safety.contains_legal_opinion`
     (rule 6.5).
4. Statements that fail are sent back to the model once
   (`config.quote_reask_limit`). After that, a statement that still fails a
   citation check is removed and logged. A statement that still gives a legal
   opinion is removed and the case is flagged for the reviewer
   (status `needs_review`).
5. The limitations text is the fixed `LIMITATIONS_TEXT`, added by code (rule
   6.6). The status is always `draft`; only the reviewer changes it.

Invalid model output is retried once (`config.invalid_output_retries`). If the
model still gives no usable answer, or a model call fails, code writes plain
statements from the evidence table instead, so the reviewer still gets a
cited report. A model failure also sets `needs_review`.

Features, the Red Team reasoning and the evidence are untrusted text and go
through `patentscout.safety` (rule 6.7).

Model calls are bounded: (1 + invalid_output_retries) for the draft plus the
same per re-ask round, so 4 with the D10 limits.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from string import Template
from typing import Mapping, NamedTuple, Optional, Sequence

from pydantic import BaseModel, ValidationError

from patentscout.agents.comparison import load_patents
from patentscout.agents.red_team import rank_patents
from patentscout.config import Config, load_config
from patentscout.llm import LLMClient, LLMError, read_prompt
from patentscout.safety import contains_legal_opinion, wrap_untrusted
from patentscout.state import (
    LIMITATIONS_TEXT,
    CaseError,
    CaseState,
    Citation,
    Feature,
    FeatureMatch,
    PatentRecord,
    Report,
    ReportStatement,
    UsageRecord,
)
from patentscout.tools.citation_checker import check_statement

logger = logging.getLogger(__name__)

AGENT = "report_writer"

_QUOTE_MARKS = re.compile(r'["“”]')
_PATENT_LIKE = re.compile(r"\b(?:[A-Z]{2,4}\d{4,}|\d{5,})\b")
_DIGIT_COMMAS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_US_PREFIX = "US"
_LEGAL_PROBLEM = "the statement gives a legal opinion"

STATUS_LABELS = {
    "draft": "Draft, awaiting reviewer approval",
    "approved": "Approved by the reviewer",
    "overridden": "Overridden by the reviewer",
}


class Evidence(NamedTuple):
    """One verified comparison row the report may cite, with its label."""

    label: str
    match: FeatureMatch


class _ModelStatement(BaseModel):
    """One statement as the model returns it: text plus evidence labels."""

    text: str
    evidence: list[str]


class _ModelAnswer(BaseModel):
    """The model's whole answer."""

    statements: list[_ModelStatement]


class Checked(NamedTuple):
    """One drafted statement after the code checks."""

    draft: _ModelStatement
    statement: Optional[ReportStatement]
    problems: tuple[str, ...]


def is_evidence(match: FeatureMatch) -> bool:
    """A covered or partial match whose quote the quote checker verified."""
    return bool(match.quote_verified and match.quote and match.verdict in ("covered", "partial"))


def build_evidence(state: CaseState) -> list[Evidence]:
    """Label every verified match, best patent first (Red Team ranking), then feature order."""
    order = {s.patent_id: i for i, s in enumerate(rank_patents(state.matches, state.candidates))}
    feature_pos = {f.feature_id: i for i, f in enumerate(state.features)}
    usable = [m for m in state.matches if is_evidence(m)]
    usable.sort(
        key=lambda m: (
            order.get(m.patent_id, len(order)),
            m.patent_id,
            feature_pos.get(m.feature_id, len(feature_pos)),
        )
    )
    return [Evidence(f"E{i}", m) for i, m in enumerate(usable, start=1)]


def parse_answer(text: str) -> list[_ModelStatement]:
    """Parse the model's JSON answer; raise ValueError if it is not in the required form."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the answer")
    try:
        answer = _ModelAnswer.model_validate_json(text[start : end + 1])
    except ValidationError as error:
        raise ValueError(
            f"not in the required JSON form ({error.error_count()} problems)"
        ) from error
    if not answer.statements:
        raise ValueError("the answer has no statements")
    return answer.statements


def _citation(match: FeatureMatch) -> Citation:
    """The citation code writes for one verified match."""
    return Citation(patent_id=match.patent_id, claim_number=match.claim_number, quote=match.quote or "")


def _numbers_outside(text: str, cited_ids: set[str]) -> list[str]:
    """Patent-like numbers in the text that the statement does not cite."""
    found = set(_PATENT_LIKE.findall(_DIGIT_COMMAS.sub("", text)))
    return sorted(
        n for n in found if n not in cited_ids and n.removeprefix(_US_PREFIX) not in cited_ids
    )


def check_draft(
    draft: _ModelStatement,
    evidence: Mapping[str, Evidence],
    collection: Mapping[str, PatentRecord],
) -> Checked:
    """Run every code check on one drafted statement; build it only if it passes."""
    text = " ".join(draft.text.split())
    labels = list(dict.fromkeys(label.strip() for label in draft.evidence))
    problems: list[str] = []
    if not text:
        problems.append("the statement is empty")
    unknown = [label for label in labels if label not in evidence]
    if not labels:
        problems.append("the statement cites no evidence")
    elif unknown:
        problems.append(f"unknown evidence labels: {', '.join(unknown)}")
    citations = [_citation(evidence[label].match) for label in labels if label in evidence]
    statement = ReportStatement(text=text, citations=citations)
    if citations:
        check = check_statement(statement, dict(collection))
        problems.extend(check.problems)
        if check.passed and not check.traced:
            problems.append("no citation traces back to a quoted patent passage")
    if _QUOTE_MARKS.search(text):
        problems.append("the text contains quotation marks; quotes belong in citations only")
    outside = _numbers_outside(text, {c.patent_id for c in citations})
    if outside:
        problems.append(f"the text names patent numbers it does not cite: {', '.join(outside)}")
    if contains_legal_opinion(text):
        problems.append(_LEGAL_PROBLEM)
    return Checked(draft, None if problems else statement, tuple(problems))


def fallback_statements(evidence: Sequence[Evidence]) -> list[_ModelStatement]:
    """Plain statements written by code from the evidence table, one per patent."""
    by_patent: dict[str, list[Evidence]] = {}
    for item in evidence:
        by_patent.setdefault(item.match.patent_id, []).append(item)
    drafts = []
    for patent_id, items in by_patent.items():
        covered = [e.match.feature_id for e in items if e.match.verdict == "covered"]
        partial = [e.match.feature_id for e in items if e.match.verdict == "partial"]
        parts = [f"Patent {patent_id} has verified claim text that"]
        if covered:
            parts.append(f"covers {', '.join(covered)}")
        if covered and partial:
            parts.append("and")
        if partial:
            parts.append(f"partly covers {', '.join(partial)}")
        drafts.append(
            _ModelStatement(text=" ".join(parts) + ".", evidence=[e.label for e in items])
        )
    return drafts


def _error(message: str) -> CaseError:
    """A Report Writer error stamped now."""
    return CaseError(agent=AGENT, message=message, timestamp=datetime.now(timezone.utc))


class _Writer:
    """Runs the model calls for one case and collects usage and errors."""

    def __init__(self, llm: LLMClient, config: Config):
        """Load the prompts and start empty usage and error lists."""
        self.llm = llm
        self.config = config
        self.system = read_prompt("report_writer")
        self.user_template = Template(read_prompt("report_writer_user"))
        self.retry_template = Template(read_prompt("report_writer_retry"))
        self.fix_template = Template(read_prompt("report_writer_fix"))
        self.usage: list[UsageRecord] = []
        self.errors: list[CaseError] = []

    def ask(self, user: str, purpose: str) -> Optional[list[_ModelStatement]]:
        """One model request with the invalid-output retry; None if it never parses."""
        prompt, problem = user, ""
        attempts = 1 + self.config.invalid_output_retries
        for _ in range(attempts):
            text, usage = self.llm.complete(AGENT, self.system, prompt)
            self.usage.append(usage)
            try:
                return parse_answer(text)
            except ValueError as error:
                problem = str(error)
                logger.info("Report Writer: invalid output (%s): %s", purpose, problem)
                prompt = f"{user}\n\n{self.retry_template.substitute(problem=problem)}"
        self.errors.append(
            _error(f"Invalid model output for the {purpose} after {attempts} attempts ({problem}).")
        )
        return None

    def draft_prompt(self, state: CaseState, evidence: Sequence[Evidence]) -> str:
        """Build the drafting message; features, reasoning and evidence are fenced."""
        features = wrap_untrusted(
            "\n".join(f"{f.feature_id}: {f.text}" for f in state.features), "invention features"
        )
        finding = state.red_team
        blocker = finding.blocker_patent_id if finding and finding.blocker_patent_id else "none"
        reasoning = wrap_untrusted(
            finding.reasoning if finding and finding.reasoning else "No Red Team finding.",
            "red team reasoning",
        )
        rows = wrap_untrusted(
            "\n".join(
                f"{e.label} | patent {e.match.patent_id} | claim {e.match.claim_number or '-'} | "
                f"{e.match.feature_id} | {e.match.verdict} | {e.match.quote}"
                for e in evidence
            ),
            "verified evidence",
        )
        return self.user_template.substitute(
            features=features,
            blocker_id=blocker,
            reasoning=reasoning,
            evidence=rows,
            labels=", ".join(e.label for e in evidence),
        )

    def fix_prompt(self, draft_prompt: str, failed: Sequence[Checked]) -> str:
        """Build the message that sends failed statements back once."""
        listing = "\n".join(
            f"- Statement: {c.draft.text}\n  Cited: {', '.join(c.draft.evidence) or 'nothing'}\n"
            f"  Problems: {'; '.join(c.problems)}"
            for c in failed
        )
        return f"{draft_prompt}\n\n{self.fix_template.substitute(failed=listing)}"


def _check_all(
    drafts: Sequence[_ModelStatement],
    evidence: Mapping[str, Evidence],
    collection: Mapping[str, PatentRecord],
) -> list[Checked]:
    """Check every drafted statement."""
    return [check_draft(d, evidence, collection) for d in drafts]


def _write(
    writer: _Writer,
    state: CaseState,
    evidence: list[Evidence],
    collection: Mapping[str, PatentRecord],
) -> tuple[list[ReportStatement], bool]:
    """Draft, check, send failures back once, then remove; return statements and the legal flag."""
    by_label = {e.label: e for e in evidence}
    draft_prompt = writer.draft_prompt(state, evidence)
    drafts = writer.ask(draft_prompt, "draft")
    if drafts is None:
        writer.errors.append(_error("Statements written from the evidence table, not by the model."))
        drafts = fallback_statements(evidence)
    checked = _check_all(drafts, by_label, collection)
    kept = [c for c in checked if c.statement is not None]
    failed = [c for c in checked if c.statement is None]

    left_out = 0
    for _ in range(writer.config.quote_reask_limit):
        if not failed:
            break
        fixes = writer.ask(writer.fix_prompt(draft_prompt, failed), "re-ask")
        if fixes is None:
            break
        left_out += max(len(failed) - len(fixes), 0)
        rechecked = _check_all(fixes, by_label, collection)
        kept += [c for c in rechecked if c.statement is not None]
        failed = [c for c in rechecked if c.statement is None]

    legal = [c for c in failed if _LEGAL_PROBLEM in c.problems]
    if failed:
        writer.errors.append(
            _error(
                f"Removed {len(failed)} statement(s) that still failed the checks after "
                f"one re-ask: {'; '.join(p for c in failed for p in c.problems)}"
            )
        )
    if left_out:
        logger.info("Report Writer: the model left out %d failed statement(s) on re-ask", left_out)
    if legal:
        writer.errors.append(
            _error(
                f"{len(legal)} statement(s) gave a legal opinion even after a re-ask and "
                "were removed. Case flagged for the reviewer."
            )
        )
    return [c.statement for c in kept if c.statement is not None], bool(legal)


def run(
    state: CaseState,
    *,
    llm: Optional[LLMClient] = None,
    collection: Optional[Mapping[str, PatentRecord]] = None,
    config: Optional[Config] = None,
) -> CaseState:
    """Fill `report` with a cited draft; every statement passes the code checks."""
    config = config or load_config()
    evidence = build_evidence(state)
    statements: list[ReportStatement] = []
    errors: list[CaseError] = []
    usage: list[UsageRecord] = []
    flagged = False

    if evidence:
        if collection is None:
            try:
                collection = load_patents(config, sorted({e.match.patent_id for e in evidence}))
            except FileNotFoundError as error:
                errors.append(_error(f"Collection unavailable, no statements written: {error}"))
                collection = None
        if collection is not None:
            writer = _Writer(llm or LLMClient(config), config)
            try:
                statements, legal = _write(writer, state, evidence, collection)
                flagged = legal
            except LLMError as error:
                writer.errors.append(
                    _error(f"Model call failed: {error}. Statements written from the evidence table.")
                )
                checked = _check_all(
                    fallback_statements(evidence), {e.label: e for e in evidence}, collection
                )
                statements = [c.statement for c in checked if c.statement is not None]
                flagged = True
            errors += writer.errors
            usage += writer.usage
        else:
            flagged = True

    report = Report(statements=statements, limitations=LIMITATIONS_TEXT, status="draft")
    updates: dict = {
        "report": report,
        "usage": state.usage + usage,
        "errors": state.errors + errors,
    }
    if flagged:
        updates["status"] = "needs_review"
    logger.info(
        "Report Writer on %s: %d statements from %d evidence rows, flagged %s",
        state.case_id,
        len(statements),
        len(evidence),
        flagged,
    )
    return state.model_copy(update=updates)


def _status_label(report: Report) -> str:
    """The reader-facing label for the report status."""
    return STATUS_LABELS.get(report.status, report.status)


def unmatched_features(state: CaseState) -> list[Feature]:
    """Features that no compared patent covers, even partly, with a verified quote."""
    matched = {m.feature_id for m in state.matches if is_evidence(m)}
    return [f for f in state.features if f.feature_id not in matched]


def _unmatched_section(state: CaseState) -> list[str]:
    """Report lines listing the unmatched features, worked out in code, not by the model."""
    if not state.features:
        return []
    lines = ["", "## Features with no match in the compared patents", ""]
    missing = unmatched_features(state)
    if not missing:
        return lines + ["_Every feature has at least a partial match with a verified claim quote._"]
    lines += [f"- **{f.feature_id}**: {' '.join(f.text.split())}" for f in missing]
    return lines + [
        "",
        "None of the compared patents has a verified claim quote for these features. "
        "That does not show they are new: see the limitations.",
    ]


def render_markdown(state: CaseState) -> str:
    """Render the report as markdown for the review screen and sample reports."""
    report = state.report
    lines = [f"# Novelty report: case {state.case_id}", ""]
    if report is None:
        return "\n".join(lines + ["_No report has been written for this case._"])
    lines += [f"**Status:** {_status_label(report)}", "", "## Findings", ""]
    numbers: dict[tuple[str, Optional[int], str], int] = {}
    for position, statement in enumerate(report.statements, start=1):
        refs = []
        for citation in statement.citations:
            key = (citation.patent_id, citation.claim_number, citation.quote)
            numbers.setdefault(key, len(numbers) + 1)
            refs.append(f"[{numbers[key]}]")
        lines.append(f"{position}. {statement.text} {''.join(refs)}".rstrip())
    if not report.statements:
        lines.append("_No statement could be backed by a verified claim quote._")
    lines += _unmatched_section(state)
    lines += ["", "## Citations", ""]
    for (patent_id, claim_number, quote), number in numbers.items():
        claim = f", claim {claim_number}" if claim_number else ""
        text = " ".join(quote.split())
        lines.append(f"[{number}] Patent {patent_id}{claim}: \"{text}\"")
    if not numbers:
        lines.append("_None._")
    lines += ["", "## Limitations", "", report.limitations]
    return "\n".join(lines)
