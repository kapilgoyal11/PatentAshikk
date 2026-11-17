"""Verify report citations against the collection. Owner: Karan.

STUB with the final signature. A citation is valid when its patent exists in
the collection (CLAUDE.md section 6.4) and its quote, if any, is found by the
quote checker (section 6.3). Karan extends this in his stage.
"""

from __future__ import annotations

from patentscout.state import Citation, PatentRecord
from patentscout.tools.quote_checker import check_quote


def check_citation(citation: Citation, collection: dict[str, PatentRecord]) -> bool:
    """Return whether the citation points at a real patent and a real quote."""
    patent = collection.get(citation.patent_id)
    if patent is None:
        return False
    if citation.quote:
        return check_quote(citation.quote, patent).found
    return True
