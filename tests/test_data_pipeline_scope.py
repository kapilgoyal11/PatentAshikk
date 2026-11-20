"""D1 collection scope and D5 domain split on CPC codes."""

from __future__ import annotations

import pytest

from patentscout.data_pipeline.scope import (
    domains_for_code,
    domains_for_codes,
    in_scope,
    parse_cpc,
)


@pytest.mark.parametrize(
    ("code", "domains"),
    [
        ("H01M10/44", {"chemistry"}),
        ("H01M4/134", {"chemistry"}),
        ("H01M 50/20", {"chemistry"}),
        ("H02J7/00", {"electronics"}),
        ("H02J7/0048", {"electronics"}),
        ("H02J3/32", set()),
        ("H02J70/00", set()),
        ("G01R31/36", {"electronics"}),
        ("G01R31/367", {"electronics"}),
        ("G01R31/3865", {"electronics"}),
        ("G01R31/396", {"electronics"}),
        ("G01R31/3965", {"electronics"}),
        ("G01R31/34", set()),
        ("G01R31/40", set()),
        ("G01R31/50", set()),
        ("G01R3/36", set()),
        ("B60L58/12", {"electronics"}),
        ("B60L53/00", set()),
        ("A61N1/378", {"medical"}),
        ("A61N1/3787", {"medical"}),
        ("A61N1/375", set()),
        ("A61N1/39", set()),
        ("H01L21/00", set()),
    ],
)
def test_domains_for_code(code: str, domains: set[str]) -> None:
    """Each code lands in the D5 domain(s) the decision names, or none."""
    assert domains_for_code(code) == domains
    assert in_scope(code) == bool(domains)


def test_malformed_codes_are_out_of_scope() -> None:
    """Malformed codes parse to None and never match."""
    assert parse_cpc("H01M") is None
    assert parse_cpc("") is None
    assert domains_for_code("garbage/1") == set()


def test_patent_in_two_domains() -> None:
    """A patent with H01M and H02J 7 codes belongs to both domains."""
    assert domains_for_codes(["H01M10/44", "H02J7/00", "Y02E60/10"]) == [
        "chemistry",
        "electronics",
    ]
