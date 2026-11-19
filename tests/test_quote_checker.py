"""Quote checker tests: D12 matching, claim numbers, wrong patent (rule 6.3)."""

from __future__ import annotations

from datetime import date

from patentscout.state import Claim, PatentRecord
from patentscout.tools.quote_checker import check_quote, normalize


def _patent(*claims: str) -> PatentRecord:
    """A one-off synthetic patent with the given claim texts."""
    return PatentRecord(
        patent_id="FIXQ0001",
        title="Fake quote test patent",
        abstract="Synthetic.",
        claims=[Claim(number=i + 1, text=text) for i, text in enumerate(claims)],
        filing_date=date(2015, 1, 1),
        grant_date=date(2017, 1, 1),
        cpc_codes=["H01M 10/00"],
    )


def test_exact_quote_passes_with_claim_number(collection_by_id: dict) -> None:
    """A verbatim passage verifies and reports its claim."""
    result = check_quote(
        "wherein the thermal cutoff circuit opens above a preset temperature",
        collection_by_id["FIX0001"],
    )
    assert result.found and result.claim_number == 2


def test_altered_quote_fails(collection_by_id: dict) -> None:
    """Changing one word makes the quote fail."""
    result = check_quote(
        "a thermal cutoff circuit attached to a cell stack", collection_by_id["FIX0001"]
    )
    assert not result.found and result.claim_number is None


def test_quote_is_case_sensitive(collection_by_id: dict) -> None:
    """D12 is case-sensitive: a change of letter case fails."""
    result = check_quote(
        "A Thermal Cutoff Circuit connected to a cell stack",
        collection_by_id["FIX0001"],
    )
    assert not result.found


def test_quote_from_a_different_patent_fails(collection_by_id: dict) -> None:
    """A real quote checked against the wrong patent fails."""
    quote = "compute state of charge from measured cell voltage and current"
    assert check_quote(quote, collection_by_id["FIX0003"]).found
    assert not check_quote(quote, collection_by_id["FIX0001"]).found


def test_whitespace_typographic_quotes_and_dashes_are_normalized() -> None:
    """Curly quotes, en/em dashes and extra spaces match their plain forms (D12)."""
    patent = _patent(
        'A lithium-ion cell having a "soft" pouch and a cap - sealed edge.'
    )
    quote = "lithium–ion  cell having a “soft”\n pouch and a cap — sealed"
    result = check_quote(quote, patent)
    assert result.found and result.claim_number == 1


def test_typographic_marks_in_claim_text_also_normalize() -> None:
    """Normalization applies to the claim side too."""
    patent = _patent("A cell’s anode—cathode spacing.")
    assert check_quote("A cell's anode-cathode spacing", patent).found


def test_quote_spanning_two_claims_fails() -> None:
    """A quote must sit inside one claim, not across a claim boundary."""
    patent = _patent("A battery comprising a cell.", "The battery of claim 1, wherein")
    assert not check_quote("comprising a cell. The battery of claim 1", patent).found


def test_empty_quote_fails(collection_by_id: dict) -> None:
    """An empty or blank quote never verifies."""
    assert not check_quote("", collection_by_id["FIX0001"]).found
    assert not check_quote("   \n ", collection_by_id["FIX0001"]).found


def test_normalize_keeps_case_and_words() -> None:
    """Normalization changes only spacing, quote marks and dashes."""
    assert normalize("  A—B ‘c’  D ") == "A-B 'c' D"
