# Work log

One dated line per pull request, under your own name. Append only.

## Siddharth

## Kapil

- 2026-11-17: Foundation (Stage 1): team rules and confirmed decisions; config, state contracts, llm wrapper, safety stub; five agent stubs and three tool stubs; LangGraph pipeline with both human checkpoints, early-stop and failure routes, checkpointer; run command; fixtures and test case tooling; CI and PR template; 34 offline tests.

- 2026-11-19: Fix llm.py: removed the temperature parameter that the Anthropic API now rejects (found by Ishaan); added a real-mode test that checks every request argument against the pinned SDK; amended D6.

## Albarrak

## Ishaan

## Karan

## Hamdan

- 2026-11-17: Quote checker and Comparison agent (Stage 1): D12 quote matching; one model call per top candidate with every quote verified in code, one re-ask, unverified quotes dropped as not_verified; invalid-output retry; D11b early stop; markdown table renderer; untrusted text through safety.py; 31 offline tests.
