"""Try the Feature Parser on the real model with three example descriptions.

Not a test: it needs ANTHROPIC_API_KEY in .env, calls the paid API (three
calls, plus at most one retry each) and prints what came back so a human can
read it. Owner: Ishaan.

Usage:
    python scripts/try_feature_parser.py
    python scripts/try_feature_parser.py --text "Your own invention description"
    python scripts/try_feature_parser.py --case testcases/chemistry/12463249.json --phrasing claims

With --case, the input is that test case's claims text (read from
DATA_DIR/collection.parquet, as the evaluation runner builds it) or its
rewrite, and the output adds a term check: which exact technical terms in the
input (anything with a digit, such as numbers, ranges and formulas, and long
words) appear in some feature's search terms. Only features are printed,
never the claims. Do not run --phrasing claims on a case whose rewrite you
may still have to write.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from patentscout.agents import feature_parser  # noqa: E402
from patentscout.agents.comparison import load_patents  # noqa: E402
from patentscout.config import Config, load_config  # noqa: E402
from patentscout.eval.cases import initial_state, invention_text  # noqa: E402
from patentscout.state import CaseState  # noqa: E402
from patentscout.testcase import load_testcase  # noqa: E402

_LONG_WORD = 10
# Claim filler words that are long but carry no technical meaning.
_FILLER = {
    "comprising", "comprises", "configured", "corresponding", "respectively",
    "therebetween", "thereof", "therein", "including", "independently",
    "predetermined", "substantially", "accordance", "plurality",
}

# Three fields on purpose: the parser must not be battery-specific.
EXAMPLES = {
    "battery chemistry": (
        "Our rechargeable cell uses a silicon-carbon composite anode, where "
        "silicon nanoparticles are embedded in a porous carbon matrix that "
        "leaves room for the silicon to swell. The electrolyte includes a "
        "fluorinated additive that forms a stable protective film on the "
        "anode surface. The cathode is a nickel-rich layered oxide coated "
        "with a thin layer of aluminum oxide to slow down side reactions."
    ),
    "medical device (another field)": (
        "A wearable patch measures blood glucose through the skin. It has an "
        "array of tiny hollow microneedles that draw interstitial fluid into "
        "a channel. An enzyme electrode in the channel produces a current "
        "proportional to glucose level. A flexible circuit on the patch "
        "sends readings to a phone over Bluetooth every five minutes."
    ),
    "vague (should stop early)": (
        "A much better battery that charges faster, lasts longer and is "
        "safer than anything on the market today."
    ),
}


def _show(name: str, state: CaseState) -> None:
    """Print one result in a readable form."""
    print(f"\n=== {name} ===")
    if state.errors:
        for error in state.errors:
            print(f"ERROR ({error.agent}): {error.message}")
    if state.early_stop.triggered:
        print(f"EARLY STOP: {state.early_stop.reason}")
    for feature in state.features:
        print(f"{feature.feature_id}. {feature.text}")
        print(f"    search terms: {', '.join(feature.search_terms)}")
    for usage in state.usage:
        print(
            f"[{usage.model}: {usage.input_tokens} in / {usage.output_tokens} out "
            f"tokens, ${usage.cost:.4f}, {usage.seconds:.1f}s]"
        )


def _exact_terms(text: str) -> list[str]:
    """Input terms keyword search depends on: tokens with a digit, and long words."""
    body = re.sub(r"(?m)^\s*\d+\.\s", "", text)
    body = re.sub(r"\bclaim \d+\b", "", body, flags=re.I)
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9.%/+\-]*[A-Za-z0-9%]|[0-9]", body)
    seen: dict[str, str] = {}
    for token in tokens:
        if token.lower() in _FILLER:
            continue
        if any(ch.isdigit() for ch in token) or len(token) >= _LONG_WORD:
            seen.setdefault(token.lower(), token)
    return list(seen.values())


def _show_term_check(text: str, state: CaseState) -> None:
    """Print which exact input terms survive into the features' search terms."""
    terms = " | ".join(t.lower() for f in state.features for t in f.search_terms)
    exact = _exact_terms(text)
    kept = [t for t in exact if t.lower() in terms]
    lost = [t for t in exact if t.lower() not in terms]
    print(f"\n--- term check: {len(kept)} of {len(exact)} exact input terms kept ---")
    print(f"kept: {', '.join(kept) or '(none)'}")
    print(f"lost: {', '.join(lost) or '(none)'}")


def _case_state(path: str, phrasing: str, config: Config) -> CaseState | None:
    """Build the evaluation runner's input state for one case and phrasing."""
    case = load_testcase(path)
    patents = load_patents(config, [case.patent_id]) if phrasing == "claims" else {}
    text = invention_text(case, phrasing, patents)  # type: ignore[arg-type]
    if not text:
        print(f"No {phrasing} text for {case.case_id} (is DATA_DIR set to the built collection?)")
        return None
    return initial_state(case, phrasing, text)  # type: ignore[arg-type]


def main(argv: list[str] | None = None) -> int:
    """Run the examples, one --text, or one --case on the real model; return an exit code."""
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    parser = argparse.ArgumentParser(description="Try the Feature Parser.")
    parser.add_argument("--text", help="Run one description of your own instead")
    parser.add_argument("--case", help="Run one test case file instead")
    parser.add_argument("--phrasing", choices=["claims", "rewrite"], default="claims")
    args = parser.parse_args(argv)

    config = load_config()
    if config.fake_llm or not config.anthropic_api_key:
        print("Needs a real model: set ANTHROPIC_API_KEY and PATENTSCOUT_FAKE_LLM=0 in .env")
        return 1

    if args.case:
        state = _case_state(args.case, args.phrasing, config)
        if state is None:
            return 1
        result = feature_parser.run(state, config=config)
        _show(f"{state.case_id}", result)
        _show_term_check(state.invention_text, result)
        return 0

    examples = {"your text": args.text} if args.text else EXAMPLES
    for name, text in examples.items():
        state = CaseState(case_id="TRY", invention_text=text, cutoff_date=date.today())
        _show(name, feature_parser.run(state, config=config))
    return 0


if __name__ == "__main__":
    sys.exit(main())
