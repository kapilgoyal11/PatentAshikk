"""Tool tests: date cutoff, quote verification, citations, overlap check."""

from __future__ import annotations

from datetime import date

from patentscout.config import Config
from patentscout.state import Citation, PatentRecord
from patentscout.tools.citation_checker import check_citation
from patentscout.tools.overlap_check import is_flagged, overlap_fraction
from patentscout.tools.quote_checker import check_quote
from patentscout.tools.retrieval import Retriever

CUTOFF = date(2021, 1, 1)


def test_date_filter_never_leaks_late_patents(
    config: Config, collection: list[PatentRecord]
) -> None:
    """No search method returns a patent filed on or after the cutoff (rule 6.2)."""
    retriever = Retriever(config, collection)
    late_ids = {p.patent_id for p in collection if p.filing_date >= CUTOFF}
    assert late_ids == {"FIX0011", "FIX0012"}
    for method in (
        retriever.keyword_search,
        retriever.semantic_search,
        retriever.combined_search,
    ):
        results = method("fake battery charging cathode implants", CUTOFF, 20)
        assert results, "expected fixture hits"
        assert late_ids.isdisjoint({c.patent_id for c in results})


def test_date_filter_excludes_filing_on_cutoff_day(
    config: Config, collection: list[PatentRecord]
) -> None:
    """A patent filed exactly on the cutoff date is excluded (strictly before)."""
    retriever = Retriever(config, collection)
    results = retriever.keyword_search(
        "fake preheater fast charging", date(2020, 6, 1), 20
    )
    assert "FIX0010" not in {c.patent_id for c in results}


def test_retrieval_ranks_are_sequential(
    config: Config, collection: list[PatentRecord]
) -> None:
    """Results come back ranked 1..n with scores from code, not the model."""
    retriever = Retriever(config, collection)
    results = retriever.combined_search("fake battery", CUTOFF, 5)
    assert [c.rank for c in results] == list(range(1, len(results) + 1))
    assert all(c.score > 0 for c in results)


def test_quote_checker_accepts_real_quote(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """A verbatim claim substring verifies, with its claim number (rule 6.3)."""
    result = check_quote(
        "a thermal cutoff circuit connected to a cell stack",
        collection_by_id["FIX0001"],
    )
    assert result.found and result.claim_number == 1


def test_quote_checker_rejects_fabricated_quote(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """A made-up quote does not verify."""
    result = check_quote(
        "a quantum flux capacitor battery", collection_by_id["FIX0001"]
    )
    assert not result.found and result.claim_number is None


def test_citation_checker_requires_existing_patent(
    collection_by_id: dict[str, PatentRecord]
) -> None:
    """A citation to a patent outside the collection fails (rule 6.4)."""
    good = Citation(
        patent_id="FIX0001",
        claim_number=1,
        quote="a thermal cutoff circuit connected to a cell stack",
    )
    missing = Citation(patent_id="US9999999", quote="")
    fabricated = Citation(patent_id="FIX0001", quote="a quantum flux capacitor")
    assert check_citation(good, collection_by_id)
    assert not check_citation(missing, collection_by_id)
    assert not check_citation(fabricated, collection_by_id)


def test_overlap_check_flags_copied_rewrite() -> None:
    """A rewrite copied from the claims is flagged; an honest one is not."""
    claims = (
        "A battery module comprising a thermal cutoff circuit connected to a "
        "cell stack, wherein the circuit opens above a preset temperature."
    )
    copied = "A battery module with a thermal cutoff circuit and a cell stack."
    honest = "Our pack stops overheating by disconnecting power when sensors read hot."
    assert overlap_fraction(copied, claims) > overlap_fraction(honest, claims)
    assert is_flagged(copied, claims, threshold=0.4)
    assert not is_flagged(honest, claims, threshold=0.4)


def test_overlap_check_empty_rewrite_is_zero() -> None:
    """An empty rewrite has overlap 0.0 instead of dividing by zero."""
    assert overlap_fraction("", "any claim text") == 0.0
