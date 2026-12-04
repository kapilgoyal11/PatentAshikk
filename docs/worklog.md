# Work log

One dated line per pull request, under your own name. Append only.

## Siddharth

- 2026-11-23: Report Writer (Stage 1): real agent replacing the stub; code-built evidence list of verified quotes the model cites by label; every statement checked in code (citation checker, traced quote, no uncited patent numbers, no quotation marks, no legal opinion) with one re-ask then removal; legal opinion after the re-ask flags the case; fixed limitations text and draft status set by code; table fallback on invalid output or model failure; markdown renderer; 21 offline tests; fake Report Writer added to the shared graph and challenge tests.
- 2026-11-23: Review screen (Stage 2): review desk with the queue (agent failures, early stops, draft reports), full case view, approve or override with notes saved as a ReviewDecision and the graph resumed from its checkpoint, new-case submission; Streamlit screen on top; shares checkpoints.db with patentscout.run and loads it strictly; reviewer checklist; 21 offline tests; fixture pipeline run end to end through the screen.
- 2026-11-23: Sample reports script (Stage 3): scripts/make_sample_reports.py renders the three sample novelty reports from saved evaluation runs (one per domain, rule-based pick or --cases), with the evidence behind each report and a README explaining every pick; no model call; 7 offline tests.
- 2026-11-23: Usefulness rating form (Stage 3): docs/usefulness_rating_form.md (question, 1-5 scale, rater types team/classmate/professional) and results/usefulness_ratings.csv (header only, ready for ratings); 5 offline tests check every row the team adds.
- 2026-11-23: Report Writer follow-up (Stage 3): prompt asks for the JSON object only (4 v1 reports were cut off by text before the JSON); the report now lists features with no verified match, worked out in code; 4 offline tests.
- 2026-11-23: Demo script (Stage 3): docs/demo_script.md with demo case selection rules, night-before setup with two saved backup runs, step-by-step demo with who speaks, timing, failure plan and recorded backup.
- 2026-11-23: Fix the review screen start command: plain `streamlit run patentscout/review/app.py` fails with "No module named patentscout"; the demo script, reviewer checklist, notes and app docstring now say `python -m streamlit run`, and the demo script hides the Deploy button for the projector.
- 2026-11-23: Sample reports and usefulness ratings (Stage 4): the 3 sample reports from the full run copied unchanged into results/sample_reports/, team ratings in results/usefulness_ratings.csv with rater_type "team member" (form and row checks updated), Stage 3 notes rewritten with walkthrough, limitations and five questions per part.
- 2026-11-24: Docker container (professor's request): Dockerfile (Python 3.11, CPU-only PyTorch, embedding model baked in, non-root user), docker-compose.yml (review screen on 8501, data folder mounted at /data, key from .env), .dockerignore, docs/docker.md; 5 offline checks. Built and checked: tests pass inside the image and the review screen loads.
- 2026-12-04: Docker for graders: quick start in docs/docker.md (clone, unzip the team's data zip, docker compose up; saved cases open without an API key), PyTorch install falls back to PyPI; demo_script.md updated to the demo as run (my laptop, case 12059569, two tabs, no video); Stage 4 notes; 2 more offline checks.
- 2026-12-04: README graders line: the data zip link is in the Canvas submission comment (it was not emailed). One-line fix to Albarrak's file, agreed with Siddharth.
- 2026-12-04: README graders line: the data zip link is in Section 7 of the technical report (Canvas has no comment box).

## Kapil

- 2026-11-17: Foundation (Stage 1): team rules and confirmed decisions; config, state contracts, llm wrapper, safety stub; five agent stubs and three tool stubs; LangGraph pipeline with both human checkpoints, early-stop and failure routes, checkpointer; run command; fixtures and test case tooling; CI and PR template; 34 offline tests.

- 2026-11-19: Fix llm.py: removed the temperature parameter that the Anthropic API now rejects (found by Ishaan); added a real-mode test that checks every request argument against the pinned SDK; amended D6.

- 2026-11-19: Search (Stage 2): BM25 + FAISS index build, keyword/meaning-based/combined retrieval with the date filter in code, Search agent with coverage self-check and at most two query rewrites, keyword baseline with no model, cost test script that writes docs/model_choice.md; 75 offline tests.

- 2026-11-21: Evaluation harness (Stage 3): single-model baseline with a capped JSON tool loop; runner for every case x both phrasings x three systems with saved, reusable runs, run id, config and git commit, and the D16 budget stop; every section 5.2 measure in code with n/a where it does not apply; per-case and per-domain results; hand-check sheets and ratings read-back; memorization check; rewrite overlap check against claims; 58 new offline tests.

- 2026-11-23: Fix build_index.py running out of memory on the full collection: own sparse BM25 index with the same scores (no pickle, rank-bm25 removed), embeddings saved before the keyword step and reused on rerun, collection read in batches; 8 new offline tests.

- 2026-11-23: Fix the single-model baseline being cut off by the 2048-token output limit (3 of 4 pilot runs had no final answer): its own output limit in config (8192), a warning in llm.py when a reply hits the limit, and parse_action takes the last valid JSON action like Comparison; the eval summary now lists runs that finished with recorded errors; 6 new offline tests.

- 2026-11-23: Default output limit for every model call is now a config value (8192, was a hard-coded 2048): v1 showed Comparison and Report Writer answers cut off on long claims, dropping 12 patents from comparison tables; 1 new offline test.

- 2026-11-23: Version one evaluation: search index built on the full collection; cost test, model chosen (claude-haiku-5-5, docs/model_choice.md); 10 cases x 3 systems x 2 phrasings on commit 26b1e9a for $0.97; results in results/v1/ (PatentScout recall@20 14% claims / 9% rewrite vs keyword 28% / 21%; quotes and citations 100% verified).

- 2026-11-23: Search adds the whole invention text as one more query (share 0.5 of the fused ranking, configurable) and keeps each feature's best result in the top 20; free check on v1's saved features: 13 to 27 of 116 cited patents in the top 20, features uncovered stays 0; 7 new offline tests.

- 2026-11-23: Full evaluation (Stage 4): all 30 cases x 2 phrasings x 3 systems, 180 runs finished, $2.54 of an $8 cap; results/full/ with per-case and per-domain results, outside-collection count, memorization, overlap, challenge cases, hand-check measures and recorded errors; 27 runs hit by the API credit outage deleted and rerun; notes cover the measures audit and where PatentScout does not beat a baseline.
- 2026-12-03: Renamed the project from PatentScout to PatentAshikk in every visible place (README, docs, notes, review screen title, docstrings, Docker and config comments) and the GitHub repository; package, commands, settings, prompts, the proposal file and earlier worklog lines keep their original names.
- 2026-12-04: Generated agent-graph page: scripts/draw_graph.py writes docs/langgraph.md (Mermaid) from the compiled LangGraph graph; tests check its nodes, early-stop routes, the pause before review, and that the committed page is current.

## Albarrak

- 2026-11-19: Data pipeline (Stage 1): downloaded the PatentsView bulk files (2026-04-10 release) from the USPTO Open Data Portal; Step A inspection script confirmed examiner citation flags for 2023-2025 grants; build_collection.py writes collection.parquet (128,999 patents), examiner_citations.parquet, manifest.json and the three candidate lists; docs/data_sources.md; 48 offline tests.
- 2026-11-20: Test cases (Stage 2, first batch per D13): 3 electronics cases (12479330, 12422494, 12395094) created with new_testcase.py, replacing my first three picks after Kapil's review; plain-English rewrites written by me from the abstracts only; validate_testcases.py passes.
- 2026-11-23: Test cases (Stage 2, second batch): 7 more electronics cases (12441210, 12451706, 12431717, 12358398, 12397662, 12374925, 12362589), all 10 done; plain-English rewrites written by me from the abstracts only; validate_testcases.py passes.
- 2026-11-23: Revised the 12422494 rewrite (overlap with the claims was 42%, limit 40%; 154 words) to 99 words in plain language, written by me from the abstract only.
- 2026-11-28: README final pass (Stage 3, D17): setup with conda and .env, data from the shared drive or a rebuild, build index, run one case, review screen, Docker (links docs/docker.md), tests, evaluation run/report, where results live, architecture, results and limitations from results/full, and every external AI tool the team used; every command checked against main; pytest passes.

## Ishaan

- 2026-11-17: Feature Parser (Stage 1): real agent replacing the stub; model call through llm.py with three prompt files; invention text fenced by safety.py; D9 limits and vague-input early stop enforced in code; invalid output retried once then recorded (D10); try script for three real-model examples; 20 offline tests.
- 2026-11-20: Test cases (Stage 2, first batch, D13): 2 chemistry cases, 12347881 and 12322836, from candidate rows 101-200; rewrites written by me from the abstracts only; validate_testcases passes.
- 2026-11-21: Test cases (Stage 2, second batch): 3 more chemistry cases, 12327849, 12355112 and 12327850, from candidate rows 101-200; all 5 of my chemistry cases done; rewrites written by me from the abstracts only; validate_testcases passes.
- 2026-11-24: Iteration 1 (Stage 3): failure review of v1 in docs/iteration_log.md (keyword beat PatentScout in 6 of 20 runs; three causes, evidence per case); Feature Parser keeps exact formulas, codes and ranges in search terms (prompt + code safeguard), formulas and codes kept on the v1 claims went from 1/24 to 24/24; try_feature_parser --case term check; 5 new offline tests.
- 2026-11-24: Iteration log section 5.1: full run vs v1 on the 10 shared cases (PatentScout recall@20 14% -> 28% claims, 9% -> 22% rewrites, keyword unchanged); caught up with keyword on claims, ahead on rewrites; three fixes landed together; 2 runs got worse, both listed.

## Karan

- 2026-11-17: Citation checker (Stage 1): per-statement checks (has a citation, patent exists, every quote verified by the quote checker) and the citation accuracy number; 10 offline tests.
- 2026-11-19: Test cases (Stage 2): two chemistry cases, 12506142 and 12463249, picked from the first 100 candidate rows; plain-English rewrites written from the abstract only.
- 2026-11-19: Red Team agent (Stage 3): blocker chosen in code from verified quotes, model only explains; reasoning checked for quotes, other patent numbers and legal wording with one retry; covers_all_features and early stop (D11a); one bounded extra search; 34 offline tests.
- 2026-11-20: Safety and challenge cases (Stage 4): signal scan and legal-opinion check in safety.py, 4 challenge cases (2 vague, 2 injection) with a planted patent, run_challenge_cases.py with code checks, security review doc; 35 offline tests. Not yet run on the real model.
- 2026-11-22: Challenge cases run live once on the real model with 15 decoy patents: 4 of 4 passed; result added to docs/security_review.md.
- 2026-11-23: Test cases (Stage 4): 3 more chemistry cases, 12463242, 12451520 and 12506147, from the first 100 candidate rows (granted 2023 or later, 3 to 20 examiner-cited patents in the collection, no other_domains, filed-on-or-after = 0, H01M); rewrites written from the abstracts only; word overlap with the claims 0.27 to 0.31, under the 0.4 limit; validate_testcases passes.
- 2026-11-23: Challenge cases rerun live on current main (commit 231de33) with claude-haiku-5-5 and 15 decoy patents: 4 of 4 passed; model, commit and pass/fail output added to docs/security_review.md.
- 2026-11-23: Test cases (Stage 4): revised the rewrites for 12327850, 12327849 and 12347881 (taken over from Ishaan, who owns the cases) to bring them under the 40% overlap limit; written from the abstracts only; overlap with the claims is now 0.26, 0.29 and 0.14; only plain_english_rewrite changed; validate_testcases passes.
- 2026-11-23: Safety review (known limitation): documented the false-positive log warning when "act as" appears inside a normal feature (log only, no result changes) in docs/security_review.md and my notes; safety.py not changed before the live demo; also updated my notes now that the challenge cases have run on the real model.
- 2026-12-03: Architecture diagram (professor's request): docs/architecture.png shows the five agents, the two human checkpoints, what code checks at each step and the shared plumbing, matching README section 7 and CLAUDE.md sections 4 and 6; image only, no code or README change.
- 2026-12-03: Architecture diagram: title changed to the team's project name, PatentAshikk; image only.

## Hamdan

- 2026-11-17: Quote checker and Comparison agent (Stage 1): D12 quote matching; one model call per top candidate with every quote verified in code, one re-ask, unverified quotes dropped as not_verified; invalid-output retry; D11b early stop; markdown table renderer; untrusted text through safety.py; 31 offline tests.

- 2026-11-20: Test cases (Stage 2, first batch per D13): 3 medical cases (12143776, 11938327, 12059569) created with new_testcase.py; plain-English rewrites written by me from the abstracts only; validate_testcases.py passes.

- 2026-11-20: Test cases (Stage 2): revised my own rewrites for 12143776 and 12059569 before any evaluation run, adding detail from the abstracts; 11938327 unchanged; validate_testcases.py passes.

- 2026-11-20: Test cases (Stage 2, second batch): 7 more medical cases (11770016, 12070610, 12308665, 11938331, 11992688, 11925812, 11590351) created with new_testcase.py; plain-English rewrites written by me from the abstracts only; all 10 medical cases done; validate_testcases.py passes.

- 2026-11-21: Fix (reported by Kapil): load_patents in comparison.py returns {} for an empty id list instead of crashing with a pyarrow ArrowTypeError; 1 new offline test.

- 2026-11-23: Fix (reported by Kapil from the real-index cost test): parse_answer in comparison.py reads JSON objects one at a time with raw_decode instead of slicing first { to last }, so a second object or a trailing note with braces no longer drops the patent, and the last valid object (the model's own correction) is used; 11 new offline tests.

- 2026-11-23: Fix (reported by Kapil from the v1 pilot): when no valid answer is found, parse_answer tries once more with one closing brace added, for Haiku answers cut off before their final }; the repaired answer must still fully validate and its quotes are still checked in code; 6 new offline tests.

- 2026-11-23: Comparison prompts (Kapil's optional v1 follow-up): system, first-ask and re-ask prompts ask for the JSON only, with no reasoning before or after it, for shorter answers; 1 new offline test.

- 2026-11-23: Test cases (v1 overlap fix): rewrote 12143776 myself from the abstract, in everyday words, after v1 flagged 46% claim overlap (limit 40%); abstract overlap 31% to 15%; validate_testcases.py passes.
