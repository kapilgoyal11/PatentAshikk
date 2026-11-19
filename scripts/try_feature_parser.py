"""Try the Feature Parser on the real model with three example descriptions.

Not a test: it needs ANTHROPIC_API_KEY in .env, calls the paid API (three
calls, plus at most one retry each) and prints what came back so a human can
read it. Owner: Ishaan.

Usage:
    python scripts/try_feature_parser.py
    python scripts/try_feature_parser.py --text "Your own invention description"
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from patentscout.agents import feature_parser  # noqa: E402
from patentscout.config import load_config  # noqa: E402
from patentscout.state import CaseState  # noqa: E402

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


def main(argv: list[str] | None = None) -> int:
    """Run the examples (or one --text) on the real model; return an exit code."""
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    parser = argparse.ArgumentParser(description="Try the Feature Parser.")
    parser.add_argument("--text", help="Run one description of your own instead")
    args = parser.parse_args(argv)

    config = load_config()
    if config.fake_llm or not config.anthropic_api_key:
        print("Needs a real model: set ANTHROPIC_API_KEY and PATENTSCOUT_FAKE_LLM=0 in .env")
        return 1

    examples = {"your text": args.text} if args.text else EXAMPLES
    for name, text in examples.items():
        state = CaseState(case_id="TRY", invention_text=text, cutoff_date=date.today())
        _show(name, feature_parser.run(state, config=config))
    return 0


if __name__ == "__main__":
    sys.exit(main())
