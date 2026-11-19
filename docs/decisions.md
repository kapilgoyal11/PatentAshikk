# Decisions the proposal leaves open

The proposal does not settle these. Each has a proposed default. Nobody builds
on a PROPOSED decision. The team confirms or changes each one, and Kapil edits
the status to CONFIRMED in the foundation pull request.

All defaults below were confirmed by the team, relayed by Kapil on 2026-11-17.
D16 and D18 are confirmed as written: each defers its final value to the dated
step it names, and nothing may depend on that value until it is recorded here.

| # | Decision | Proposed default | Status |
|---|---|---|---|
| D1 | Collection scope | U.S. utility patents with any current CPC code in H01M, H02J 7, G01R 31/36 to 31/396, B60L 58, or A61N 1/378, granted from 2001-01-01 through the latest bulk release. Albarrak reports the size; narrow the years if it is too large. | CONFIRMED |
| D2 | Text kept per patent | Title, abstract, and claims. No description text. | CONFIRMED |
| D3 | Which citations count as the answer key | Examiner citations to granted U.S. patents only. Citations to applications, foreign patents and papers are excluded and counted separately. | CONFIRMED |
| D4 | Test patent selection | Granted 2023-01-01 or later, in the collection, with at least 3 examiner-cited patents inside the collection. 10 per domain. | CONFIRMED |
| D5 | Domain split by class | Chemistry: H01M. Electronics: H02J 7, G01R 31/36 to 31/396, B60L 58. Medical: A61N 1/378, or an H01M patent whose claims are for an implantable or wearable device. The domain owner judges edge cases. | CONFIRMED |
| D6 | Model provider and model | Anthropic API. Development on `claude-haiku-5-5`. Kapil's cost test compares it with `claude-sonnet-5-5` and picks one. ~~Temperature 0.~~ No sampling parameters: Anthropic API version 2026-10-21 rejects temperature, top_p and top_k with a 400 error, so every call uses the provider default (amended by Kapil, 2026-11-19, after Ishaan found every real call failing). Model output therefore varies between fresh runs; reproducibility rests on saved runs and on exact work in code. Kapil confirms current model names and prices. | CONFIRMED |
| D7 | Embedding model | Local `BAAI/bge-small-en-v1.5` through sentence-transformers. No key needed. Embed title, abstract and first independent claim. | CONFIRMED |
| D8 | Combining keyword and meaning-based results | Reciprocal rank fusion with equal weights to start. Weights live in config. This is a candidate for the documented improvement. | CONFIRMED |
| D9 | Feature Parser limits | 3 to 8 features. Input is too vague when fewer than 3 concrete technical features can be found. | CONFIRMED |
| D10 | Retry limits | Search: 2 (proposal). Red Team extra search: 1 (proposal). Quote re-ask: 1. Invalid model output: 1. Model call timeout: 120 seconds. | CONFIRMED |
| D11 | Early stop rules | (a) Red Team finds one patent with a verified quote for every feature. (b) Evidence unclear: vague input, or a feature with no candidate after all retries, or more than half of quotes failing verification. | CONFIRMED |
| D12 | Quote matching | Exact match after normalizing whitespace and typographic quotes and dashes. Case-sensitive. | CONFIRMED |
| D13 | "First 10 cases" for version one | 4 chemistry (2 Ishaan, 2 Karan), 3 electronics, 3 medical. | CONFIRMED |
| D14 | Where built data lives | Albarrak builds the collection on his laptop and shares the built files through a team shared drive folder. Nothing large goes in git. | CONFIRMED |
| D15 | API keys | One team key with a spending cap, shared privately and stored only in each person's `.env`. Tests need no key. | CONFIRMED |
| D16 | Budget cap per evaluation run | Set by Kapil after the cost test. The harness stops when it is reached. | CONFIRMED |
| D17 | README final pass | Albarrak, because he writes the reproducibility section of the report. | CONFIRMED |
| D18 | Demo with an invention from another field | Not scheduled. Decide after November 25. | CONFIRMED |
