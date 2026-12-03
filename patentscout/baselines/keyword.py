"""Keyword search baseline. Owner: Kapil.

Proposal section 5.2: "Plain keyword search over the same collection, no AI."
The whole invention text is one BM25 query over the same collection, with the
same filing-date filter and the same top-k as PatentAshikk. No language model
and no embedding model is used anywhere in it; it tests whether AI is needed
at all.
"""

from __future__ import annotations

from typing import Optional

from patentscout.config import Config, load_config
from patentscout.state import CaseState, SearchAttempt
from patentscout.tools.retrieval import Retriever


def run(
    state: CaseState,
    *,
    retriever: Optional[Retriever] = None,
    config: Optional[Config] = None,
) -> CaseState:
    """Fill `candidates` with the BM25 top-k for the whole invention text."""
    config = config or load_config()
    retriever = retriever or Retriever.load(config)
    candidates = retriever.keyword_search(
        state.invention_text, state.cutoff_date, config.top_k
    )
    attempt = SearchAttempt(attempt=1, queries=[state.invention_text], features_uncovered=[])
    return state.model_copy(update={"candidates": candidates, "search_attempts": [attempt]})
