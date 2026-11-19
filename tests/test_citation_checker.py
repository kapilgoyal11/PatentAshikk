"""Citation checker tests: statements, patent numbers, quotes, accuracy number."""

from __future__ import annotations

from patentscout.state import Citation, PatentRecord, ReportStatement
from patentscout.tools.citation_checker import (
    check_citation,
    check_report,
    check_statement,
    citation_accuracy,
)

QUOTE_1 = "a thermal cutoff circuit connected to a cell stack"
QUOTE_2 = "a silicon coating applied to a copper current collector"


def _good(patent_id: str = "FIX0001", quote: str = QUOTE_1) -> ReportStatement:
    """Build a statement with one real citation."""
    return ReportStatement(
        text="The patent claims this feature.",
        citations=[Citation(patent_id=patent_id, claim_number=1, quote=quote)],
    )


def test_fully_cited_report_passes(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """Every statement has real patents and real quotes: all pass, accuracy 1.0."""
    report = check_report(
        [_good("FIX0001", QUOTE_1), _good("FIX0002", QUOTE_2)], collection_by_id
    )
    assert all(result.passed for result in report.statements)
    assert all(result.problems == () for result in report.statements)
    assert report.citation_accuracy == 1.0


def test_statement_without_citation_fails(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """A statement with no citation fails (no uncited statement may pass)."""
    result = check_statement(ReportStatement(text="Unsupported claim."), collection_by_id)
    assert not result.passed and not result.traced
    assert result.problems == ("statement has no citation",)


def test_made_up_patent_number_fails(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """A citation to a patent that is not in the collection fails (rule 6.4)."""
    statement = _good("US9999999", QUOTE_1)
    result = check_statement(statement, collection_by_id)
    assert not result.passed
    assert "US9999999 is not in the collection" in result.problems[0]


def test_quote_not_in_patent_fails(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """A quote that is not in the cited patent's claims fails (rule 6.3)."""
    result = check_statement(
        _good("FIX0001", "a quantum flux capacitor battery"), collection_by_id
    )
    assert not result.passed
    assert "quote not found in patent FIX0001" in result.problems[0]


def test_quote_from_a_different_patent_fails(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """A real quote attached to the wrong patent fails."""
    result = check_statement(_good("FIX0002", QUOTE_1), collection_by_id)
    assert not result.passed


def test_one_bad_citation_fails_the_statement(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """A statement with one real and one fake citation fails, and says why."""
    statement = ReportStatement(
        text="Two sources.",
        citations=[
            Citation(patent_id="FIX0001", quote=QUOTE_1),
            Citation(patent_id="FIX0002", quote="not in this patent at all"),
        ],
    )
    result = check_statement(statement, collection_by_id)
    assert not result.passed
    assert len(result.problems) == 1


def test_accuracy_on_a_mixed_report(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """Two good, one uncited, one fake quote: 2 of 4 statements trace back."""
    statements = [
        _good("FIX0001", QUOTE_1),
        _good("FIX0002", QUOTE_2),
        ReportStatement(text="No citation."),
        _good("FIX0001", "a quantum flux capacitor battery"),
    ]
    report = check_report(statements, collection_by_id)
    assert [result.passed for result in report.statements] == [True, True, False, False]
    assert [result.index for result in report.statements] == [0, 1, 2, 3]
    assert report.citation_accuracy == 0.5


def test_patent_only_citation_passes_but_is_not_a_quoted_passage(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """A real patent with no quote passes the checks but is not a quoted passage."""
    statement = ReportStatement(
        text="See this patent.", citations=[Citation(patent_id="FIX0001")]
    )
    result = check_statement(statement, collection_by_id)
    assert result.passed and not result.traced
    assert citation_accuracy([result]) == 0.0


def test_empty_report_has_no_accuracy(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """An empty report gives None (does not apply) instead of dividing by zero."""
    report = check_report([], collection_by_id)
    assert report.statements == ()
    assert report.citation_accuracy is None


def test_check_citation_signature_still_works(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """The foundation's check_citation still returns a bool (Report Writer uses it)."""
    assert check_citation(Citation(patent_id="FIX0001", quote=QUOTE_1), collection_by_id)
    assert not check_citation(Citation(patent_id="NOPE"), collection_by_id)
