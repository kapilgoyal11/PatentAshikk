"""Verify report citations against the collection. Owner: Karan.

Pure code, no model (CLAUDE.md section 6.1). A citation is valid when its
patent exists in the collection (section 6.4) and its quote, if any, is found
by the quote checker (section 6.3). A report statement passes when it has at
least one citation and every citation is valid. The citation accuracy measure
(proposal section 5.2) is the share of statements that trace back to a quoted
patent passage.
"""

from __future__ import annotations

import logging
from typing import NamedTuple, Optional, Sequence

from patentscout.state import Citation, PatentRecord, ReportStatement
from patentscout.tools.quote_checker import check_quote

logger = logging.getLogger(__name__)


class StatementCheck(NamedTuple):
    """The result of checking one report statement."""

    index: int
    passed: bool
    traced: bool
    problems: tuple[str, ...]


class ReportCheck(NamedTuple):
    """The result of checking a whole report."""

    statements: tuple[StatementCheck, ...]
    citation_accuracy: Optional[float]


def _citation_problem(
    citation: Citation, collection: dict[str, PatentRecord]
) -> Optional[str]:
    """Return why the citation is invalid, or None when it is valid."""
    patent = collection.get(citation.patent_id)
    if patent is None:
        return f"patent {citation.patent_id} is not in the collection"
    if citation.quote and not check_quote(citation.quote, patent).found:
        return f"quote not found in patent {citation.patent_id}"
    return None


def check_citation(citation: Citation, collection: dict[str, PatentRecord]) -> bool:
    """Return whether the citation points at a real patent and a real quote."""
    return _citation_problem(citation, collection) is None


def check_statement(
    statement: ReportStatement,
    collection: dict[str, PatentRecord],
    index: int = 0,
) -> StatementCheck:
    """Check one statement: it needs a citation and every citation must be valid."""
    if not statement.citations:
        return StatementCheck(index, False, False, ("statement has no citation",))
    problems = tuple(
        problem
        for problem in (
            _citation_problem(citation, collection)
            for citation in statement.citations
        )
        if problem is not None
    )
    passed = not problems
    has_quote = any(citation.quote for citation in statement.citations)
    return StatementCheck(index, passed, passed and has_quote, problems)


def citation_accuracy(results: Sequence[StatementCheck]) -> Optional[float]:
    """Return the share of statements that trace back to a quoted patent passage.

    Returns None for an empty report, because the measure does not apply.
    """
    if not results:
        return None
    return sum(result.traced for result in results) / len(results)


def check_report(
    statements: Sequence[ReportStatement], collection: dict[str, PatentRecord]
) -> ReportCheck:
    """Check every statement and compute the citation accuracy number."""
    results = tuple(
        check_statement(statement, collection, index)
        for index, statement in enumerate(statements)
    )
    accuracy = citation_accuracy(results)
    failed = sum(not result.passed for result in results)
    logger.info("citation check: %d statements, %d failed", len(results), failed)
    return ReportCheck(results, accuracy)
