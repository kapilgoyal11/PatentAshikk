"""Collection scope and domain split, from docs/decisions.md. Owner: Albarrak.

D1: U.S. utility patents with any current CPC code in H01M, H02J 7,
G01R 31/36 to 31/396, B60L 58, or A61N 1/378, granted from 2001-01-01.
D4: test candidates granted 2023-01-01 or later with at least 3
examiner-cited patents inside the collection; up to 200 listed per domain.
D5: chemistry H01M; electronics H02J 7, G01R 31/36 to 31/396, B60L 58;
medical A61N 1/378. These values are decisions, not tuning knobs, so they
live here next to the code that applies them rather than in .env.

CPC codes in the bulk files look like "H01M10/44": subclass, main group,
slash, subgroup. A subgroup is read as a decimal fraction, so "31/3865"
sits inside "31/38", and "1/3787" is a child of "1/378".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

GRANT_FROM = date(2001, 1, 1)  # D1
CANDIDATE_GRANT_FROM = date(2023, 1, 1)  # D4
CANDIDATE_MIN_CITED_IN_COLLECTION = 3  # D4
CANDIDATES_PER_DOMAIN = 200  # Albarrak's Stage 1 task, step 4

DOMAINS = ("chemistry", "electronics", "medical")
# Domain owners from CLAUDE.md section 3. Chemistry has two owners, so the
# candidate row leaves it blank and the case owner is set when picked.
DOMAIN_OWNERS = {"chemistry": "", "electronics": "Albarrak", "medical": "Hamdan"}

_CPC_PATTERN = re.compile(r"^([A-H]\d{2}[A-Z])\s*(\d+)\s*/\s*(\d+)$")


@dataclass(frozen=True)
class CpcRule:
    """A CPC range: subclass, main group and an inclusive subgroup span."""

    domain: str
    label: str
    subclass: str
    main_group: int | None = None  # None: the whole subclass
    subgroup_from: str | None = None  # None: the whole main group
    subgroup_to: str | None = None

    def matches(self, subclass: str, main_group: int, subgroup: str) -> bool:
        """True if the parsed code falls inside this rule."""
        if subclass != self.subclass:
            return False
        if self.main_group is None:
            return True
        if main_group != self.main_group:
            return False
        if self.subgroup_from is None:
            return True
        value = _subgroup_value(subgroup)
        low = _subgroup_value(self.subgroup_from)
        upper = self.subgroup_to or self.subgroup_from
        # Children of the upper bound (e.g. 3965 under 396) are inside too.
        return low <= value and (value <= _subgroup_value(upper) or subgroup.startswith(upper))


SCOPE_RULES = (
    CpcRule("chemistry", "H01M", "H01M"),
    CpcRule("electronics", "H02J 7", "H02J", 7),
    CpcRule("electronics", "G01R 31/36-31/396", "G01R", 31, "36", "396"),
    CpcRule("electronics", "B60L 58", "B60L", 58),
    CpcRule("medical", "A61N 1/378", "A61N", 1, "378"),
)


def _subgroup_value(subgroup: str) -> float:
    """Read a CPC subgroup as a decimal fraction: '36' -> 0.36, '3865' -> 0.3865."""
    return float("0." + subgroup)


def parse_cpc(code: str) -> tuple[str, int, str] | None:
    """Split 'H01M10/44' (or 'H01M 10/44') into ('H01M', 10, '44'); None if malformed."""
    match = _CPC_PATTERN.match(code.strip())
    if match is None:
        return None
    return match.group(1), int(match.group(2)), match.group(3)


def domains_for_code(code: str) -> set[str]:
    """Return the D5 domains a single CPC code belongs to (empty if out of scope)."""
    parsed = parse_cpc(code)
    if parsed is None:
        return set()
    return {rule.domain for rule in SCOPE_RULES if rule.matches(*parsed)}


def in_scope(code: str) -> bool:
    """True if the CPC code is inside the D1 collection scope."""
    return bool(domains_for_code(code))


def domains_for_codes(codes: list[str]) -> list[str]:
    """Return the sorted D5 domains of a patent from all its CPC codes."""
    found: set[str] = set()
    for code in codes:
        found |= domains_for_code(code)
    return sorted(found)


def rules_for_codes(codes: list[str]) -> list[str]:
    """Return the labels of the D1 classes a patent's CPC codes fall in."""
    found: set[str] = set()
    for code in codes:
        parsed = parse_cpc(code)
        if parsed is not None:
            found |= {rule.label for rule in SCOPE_RULES if rule.matches(*parsed)}
    return sorted(found)


def describe() -> dict[str, object]:
    """The scope as plain data, for the manifest."""
    return {
        "decisions": ["D1", "D2", "D3", "D4", "D5"],
        "patent_type": "U.S. utility, not withdrawn",
        "grant_from": GRANT_FROM.isoformat(),
        "cpc_classes": {rule.label: rule.domain for rule in SCOPE_RULES},
        "text_kept": ["title", "abstract", "claims"],
        "answer_key": "examiner citations to granted U.S. patents",
        "candidates": {
            "granted_from": CANDIDATE_GRANT_FROM.isoformat(),
            "min_examiner_cited_in_collection": CANDIDATE_MIN_CITED_IN_COLLECTION,
            "max_per_domain": CANDIDATES_PER_DOMAIN,
            "order": "newest grant first; same grant date by patent_id, highest first",
        },
    }
