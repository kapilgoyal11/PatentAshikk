"""Feature Parser agent. Owner: Ishaan.

STUB with the final signature. Splits the invention text into numbered
features with search terms, and flags vague input (D9). The real version
uses the model through `patentscout.llm` with a prompt from `prompts/`.
"""

from __future__ import annotations

import re

from patentscout.state import CaseState, EarlyStop, Feature

_MIN_WORDS_PER_FEATURE = 5


def run(state: CaseState) -> CaseState:
    """Fill `features`, or trigger the early stop when the input is too vague."""
    sentences = [
        s.strip() for s in re.split(r"[.;]\s*", state.invention_text) if s.strip()
    ]
    features = [
        Feature(
            feature_id=f"F{i + 1}",
            text=sentence,
            search_terms=[w.lower() for w in sentence.split()[:4]],
        )
        for i, sentence in enumerate(sentences)
        if len(sentence.split()) >= _MIN_WORDS_PER_FEATURE
    ]
    if len(features) < 3:
        return state.model_copy(
            update={
                "early_stop": EarlyStop(
                    triggered=True,
                    reason=(
                        "Input too vague: fewer than 3 concrete technical "
                        "features found (D9, D11b)."
                    ),
                )
            }
        )
    return state.model_copy(update={"features": features[:8]})
