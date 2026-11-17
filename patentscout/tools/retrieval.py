"""Search over the patent collection. Owner: Kapil (real build: Stage 2).

STUB. The Retriever interface below is final; Stage 2 replaces the naive
scoring with BM25 + FAISS and reciprocal rank fusion (D7, D8). The
filing-date filter already runs in code here and must stay in code
(CLAUDE.md section 6.2).
"""

from __future__ import annotations

from datetime import date

from patentscout.config import Config
from patentscout.state import Candidate, PatentRecord


class Retriever:
    """Keyword, meaning-based and combined search over one collection."""

    def __init__(self, config: Config, collection: list[PatentRecord]):
        """Hold the config and the collection to search."""
        self.config = config
        self.collection = collection

    def _date_filtered(self, cutoff_date: date) -> list[PatentRecord]:
        """Return only patents filed strictly before the cutoff date."""
        return [p for p in self.collection if p.filing_date < cutoff_date]

    def _score(self, query: str, patent: PatentRecord) -> float:
        """Stub scoring: share of query words found in title plus abstract."""
        words = [w for w in query.lower().split() if w]
        if not words:
            return 0.0
        text = f"{patent.title} {patent.abstract}".lower()
        return sum(1 for w in words if w in text) / len(words)

    def _ranked(
        self, query: str, cutoff_date: date, top_k: int, method: str
    ) -> list[Candidate]:
        """Score, sort and rank the date-filtered collection."""
        scored = [
            (self._score(query, p), p) for p in self._date_filtered(cutoff_date)
        ]
        scored = [(s, p) for s, p in scored if s > 0]
        scored.sort(key=lambda pair: (-pair[0], pair[1].patent_id))
        return [
            Candidate(
                patent_id=p.patent_id, rank=i + 1, score=s, method=method  # type: ignore[arg-type]
            )
            for i, (s, p) in enumerate(scored[:top_k])
        ]

    def keyword_search(
        self, query: str, cutoff_date: date, top_k: int
    ) -> list[Candidate]:
        """STUB keyword search; Stage 2 replaces this with BM25."""
        return self._ranked(query, cutoff_date, top_k, "keyword")

    def semantic_search(
        self, query: str, cutoff_date: date, top_k: int
    ) -> list[Candidate]:
        """STUB meaning-based search; Stage 2 replaces this with FAISS (D7)."""
        return self._ranked(query, cutoff_date, top_k, "semantic")

    def combined_search(
        self, query: str, cutoff_date: date, top_k: int
    ) -> list[Candidate]:
        """STUB combined search; Stage 2 replaces this with rank fusion (D8)."""
        return self._ranked(query, cutoff_date, top_k, "combined")
