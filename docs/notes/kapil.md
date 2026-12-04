# Kapil's notes

## Stage 1: Foundation (2026-11-17)

### What I built and why, in plain English

The foundation is a complete skeleton of PatentAshikk that runs end to end
today, on fake data, so all five teammates can build their parts in parallel
without waiting on each other or breaking each other.

**The contracts come first.** `patentscout/state.py` defines every data
shape the agents pass around (features, candidates, matches, the report, and
the one big `CaseState` that holds a whole case). Once this merges, agents
only talk to each other through these models, and only I may change the file.
That is what makes parallel work safe: Ishaan's Feature Parser and Hamdan's
Comparison agent can be built the same week because both already know exactly
what a `Feature` and a `FeatureMatch` look like.

**Settings live in one place.** `config.py` reads every threshold, model
name, price, retry limit and path from the environment (`.env`), with
defaults that mirror `docs/decisions.md`. Nothing is hardcoded, so the
documented improvement later (for example changing fusion weights, D8) is a
config change we can measure, not a code hunt.

**One door to the model.** `llm.py` is the only place that calls the
Anthropic API. It has a fake mode that returns canned answers, which is how
every test runs offline with no key and no cost. Every call, real or fake,
returns a `UsageRecord` (tokens, cost, seconds) — that is the raw material
for the cost test (Stage 2) and the time-and-cost measure (Stage 3).

**The pipeline is real; the agents are stand-ins.** `graph.py` wires
Feature Parser → Search → Comparison → Red Team → Report Writer in LangGraph
exactly as the proposal draws it. The five agents are stubs with final
signatures and canned output, each marked with its owner. The routing is the
real thing, though: every agent runs inside a guard, so a crash is recorded
on the case and sent to the reviewer instead of killing the run; the
early-stop conditions (D11) route straight to the reviewer; and a
checkpointer saves every case so re-running reuses saved results. Both human
checkpoints are implemented as one interrupt before the `review` node —
early-stop arrivals are checkpoint 1, normal arrivals are checkpoint 2, and
in both the pipeline freezes until a human records approve or override.

**Test cases are born clean.** `scripts/new_testcase.py` creates a case
file from a candidate row and prints only the abstract, so whoever writes the
plain-English rewrite never sees the claims (that is the leak the proposal
worries about). `tools/overlap_check.py` is the word-overlap tripwire for
rewrites that copy claim language, and `scripts/validate_testcases.py` checks
every committed case file.

**The repo enforces its own rules.** GitHub Actions runs pytest on every
pull request; the PR template asks for proposal section, rubric rows, tests
and what the human verified; `.gitignore` keeps data, indexes and `.env` out.

### Known limitations and failure cases

- The five agents are stubs with canned output. The pipeline proves the
  plumbing, not the search quality. FIXCASE1's "results" are hardwired.
- The Feature Parser stub detects vagueness by sentence length, not meaning.
  A long but empty description would pass; Ishaan's real agent fixes that.
- The quote checker stub normalizes whitespace only. The full D12 rules
  (typographic quotes, dashes) are Hamdan's.
- If a paused case is resumed without a review decision, the review node
  logs a warning and the case ends still marked `awaiting_review`; the run
  command refuses to do this, but direct graph use could. Siddharth's review
  screen should always set a decision before resuming.
- `requirements.txt` pins heavy search dependencies (faiss, sentence-
  transformers) that Stage 1 never imports, so the first CI run is slow
  (~minutes) until the pip cache warms.
- Costs are recorded as 0.0 until I fill real prices into
  `PATENTSCOUT_MODEL_PRICES` before the cost test.

### Five questions the professor could ask, with answers

1. **Why build stubs instead of starting with the real Search agent?**
   Five people build in parallel for four weeks. The expensive failure is
   integration: two agents disagreeing about data shapes in week three. The
   foundation fixes every interface and proves the pipeline end to end first,
   so each later pull request replaces one stub behind an unchanged contract.

2. **How do your two human checkpoints actually work in code?**
   Both are the same LangGraph interrupt before the `review` node. The graph
   pauses there and saves the case. Checkpoint 1 is reaching it early: the
   early-stop routes (vague input, uncovered features, failed quotes, or a
   patent that covers everything) jump past the remaining agents. Checkpoint
   2 is reaching it normally with a draft report. Either way, a human records
   approve or override, and resuming applies that decision to the case.

3. **What happens when an agent crashes mid-case?**
   The guard around every agent catches the exception, appends it to
   `CaseState.errors` with the agent's name, sets status `needs_review`, and
   routes to the reviewer. The checkpointer has already saved everything the
   case computed, so nothing is lost and nothing crashes — the proposal's
   failure rule, implemented at the graph level so no agent author can forget it.

4. **How do you keep the evaluation honest at the data level?**
   Three mechanisms live in this stage: the cutoff date is the test patent's
   filing date and the date filter runs in plain code inside retrieval, so
   search can never return a patent filed on or after it (tested, including
   the on-the-day edge); rewrites are written from the abstract only, which
   `new_testcase.py` enforces by showing nothing else; and the overlap check
   flags rewrites that copy claim terms anyway.

5. **Why does every model call go through one wrapper?**
   Four reasons: tests run offline by swapping in the fake mode; every call
   gets a `UsageRecord`, which the cost test and the time-and-cost measure
   need; timeout and the one-retry rule (D10) live in one place instead of
   five; and when the cost test picks a different model (D6), one config
   value changes the whole system.

## Stage 2: Search agent, keyword baseline, cost test (2026-11-19)

### What I built and why, in plain English

**Two search engines, one date rule.** `tools/retrieval.py` builds two
indexes over the collection. The keyword index (BM25) covers title, abstract
and every claim (D2), so it catches exact technical terms. The meaning-based
index (FAISS over `bge-small` embeddings) covers title, abstract and the
first independent claim (D7). It catches "energy storage device" when the
inventor wrote "battery". Combined search merges the two ranked lists with
reciprocal rank fusion: each patent scores weight / (60 + its rank) in each
list, and the scores add up. The weights live in config (D8), which makes
them the obvious knob for the documented improvement.

The filing-date filter runs *before* anything is scored or ranked. For BM25
it is a boolean mask; for FAISS it is an ID selector, so the vector search
never sees a late patent. A patent filed *on* the cutoff day is excluded,
because the rule is "filed before". The tests prove the filter works, not
just that late patents happen to rank low: they show the late fixtures *are*
the best matches without a cutoff, and vanish with one.

**The Search agent's feedback loop** (`agents/search.py`) follows the
proposal:
1. Each feature gets its own query, made from its search terms.
2. The per-feature result lists are fused into one top 20. Each candidate
   remembers which features' queries found it (`matched_feature_ids`).
3. The self-check: a feature is *uncovered* if none of the final 20 came
   from its query.
4. Only uncovered features go to the model, which rewrites their queries in
   patent wording. They are searched again, at most twice (D10).
5. A feature still uncovered after that means the evidence is unclear, so
   the agent sets the early stop and the case goes to the reviewer (D11b).

The model only chooses *words*. Searching, scoring, fusing, ranking and the
coverage check are all code. Every pass is saved as a `SearchAttempt`, so
the reviewer and the evaluation can see what was tried.

**The keyword baseline** (`baselines/keyword.py`) is what the proposal calls
"plain keyword search, no AI": the whole invention text as one BM25 query,
with the same collection, date filter and top 20. A test proves it never
touches a language model *or* the embedding model. The embedder loads
lazily, so keyword search never even loads it.

**The cost test** (`scripts/cost_test.py`) runs the same cases on Haiku 5.5
and Sonnet 5.5, fresh each time. It sums tokens, cost and seconds from the
`UsageRecord`s and writes `docs/model_choice.md`. That file includes a
projection of what 60 PatentAshikk runs would cost, which is the number you
need to set the D16 budget cap. The script refuses to run without an API key
or with missing or zero prices, so you can't accidentally publish $0.00
costs.

**The llm.py fix** (separate PR #4): the API now rejects `temperature`, so
every real call was failing. I removed it and added a test that checks every
request argument against the installed SDK, so the next SDK change fails
offline instead of in a demo.

### Known limitations and failure cases

- **Crowding-out.** With 8 features sharing 20 slots, a feature with decent
  results can still lose every slot to patents that match several other
  features. Then it gets rewritten and may trigger the early stop even though
  search was fine. This is the literal reading of "do the results cover every
  feature". Watch the early-stop rate in version one.
- **Real embedder never run here.** Tests use a fake hashing embedder; the
  sentence-transformers path is tested only with a stand-in module. The first
  real `build_index.py` run on your machine is its first true test (it also
  downloads the model).
- **No query instruction for BGE.** bge-small recommends a prefix on short
  queries for retrieval. We don't use one (D7 doesn't say to). It's a
  possible improvement.
- **Memory (fixed 2026-11-23).** The first real build on the full
  128,999 patents ran out of memory (about 16 GB peak) after embedding:
  `rank_bm25` kept every patent's token list and a word-count dictionary per
  patent. The keyword index is now our own sparse inverted index in numpy
  (`KeywordIndex`), built one patent at a time. The scores are the same
  Okapi formula (matched `rank_bm25` to 1e-12 on a 5,000-document test, and
  the top 20 was identical on 300 queries). At synthetic full scale it peaks
  under 4 GB, loads in under a second and answers a query in about 10 ms.
  Embeddings are saved to `vectors_cache.npz` right after they are computed,
  so a later failure doesn't cost another 20 minutes. The whole collection
  is still loaded into memory (in batches) for the build and the eval.
- **No pickle.** The keyword index is saved as plain numpy arrays
  (`keyword.npz`, loaded with `allow_pickle=False`), so loading it can't run
  code. The `rank-bm25` dependency is gone.
- **Model output varies.** With no temperature control, query rewrites
  differ between fresh runs. A rerun of a saved case reuses results, and
  retrieval itself is deterministic.
- **The README demo now needs an index.** Without one, `run.py` on a fixture
  case correctly ends in `needs_review` with "Search index not found".
- **The cost test covers only agents that exist.** Red Team and Report
  Writer are still stubs, so the 60-run projection is a floor, not a ceiling.

### Five questions the professor could ask, with answers

1. **Why both keyword and meaning-based search instead of just embeddings?**
   They fail differently. Embeddings match paraphrases but blur exact
   technical terms ("LiFePO4", "sulfide electrolyte"). BM25 nails exact terms
   but misses synonyms, which is the gap the proposal says AI must close.
   Fusing them by rank (not by raw score, which aren't comparable) gets both.
   The keyword baseline then tests whether the extra machinery actually beats
   keywords alone.

2. **How do you guarantee search can't return the answer, a patent filed
   after the test patent?** The filter is code, applied before ranking: a
   boolean mask on filing dates for BM25, and an ID selector inside the FAISS
   search. Late patents are never scored. Tests check every method, the
   exact-cutoff-day edge case, and that the late fixtures *would* rank first
   without the filter. That last test separates "filtered" from "happened to
   rank low".

3. **What does "the Search agent checks its own results" mean concretely?**
   After fusing per-feature results into a top 20, code checks each feature:
   did any of the 20 come from its query? Uncovered features, and only
   those, go to the model for a rewrite in patent wording, then get searched
   again. That happens at most twice, a limit in config. If a feature is
   still uncovered, the case early-stops to the reviewer as "evidence
   unclear" rather than producing a confident report with a hole in it.

4. **Why is the model allowed to write queries but not rank results?**
   Ranking is exact work: the proposal and CLAUDE.md rule 6.1 put it in code
   so it's reproducible and auditable. Query wording is where language
   understanding actually helps: turning "how full the battery is" into
   "state of charge estimation". So the model gets the creative step, and
   code checks its output (valid JSON, exactly the requested features, retry
   once).

5. **How did you pick the model, and how do you know a run won't blow the
   budget?** The cost test runs the same cases on both candidate models from
   the same code. It records every call's tokens, cost and time, and projects
   the 60-run evaluation cost. I compare that with output quality from the
   saved runs, record the choice in `docs/model_choice.md`, and set the D16
   cap from the projection. Stage 3's harness stops a run at that cap.

## Stage 3: Evaluation harness and single-model baseline (2026-11-21)

### What I built and why, in plain English

The proposal's central claim is a comparison: is PatentAshikk better than plain
keyword search (is AI needed at all?) and better than one AI model doing
everything (are several agents needed?). Stage 3 is the machinery that makes
that comparison fair and checkable.

**The single-model baseline** (`baselines/single_model.py`) gives one model
the same tools PatentAshikk's agents use and asks it to do the whole job. The
model replies in JSON, one action at a time:
- `search` uses the same combined search, with the same date filter;
- `read_claims` reads a patent's claims, the same collection access the
  Comparison agent has (without it, the model could not quote anything);
- `check_quote` uses the same quote checker;
- `final` gives its features, top 20, quotes, likely blocker and report.

The loop is capped at 10 steps (config), and the last step must be the final
answer. Code, not the model, runs every tool. Afterwards, code throws out any
patent number that isn't in the collection or was filed after the cutoff, and
records each one as an error. So "the model invented a patent" is counted,
not silently passed through.

**The runner** (`eval/runner.py`) runs every test case twice, once on the
patent's own claims and once on the plain-English rewrite, on all three
systems. The cutoff is always the test patent's filing date, so the test
patent itself can never be found. That's tested end to end.
- **Saving and reuse:** every run is saved the moment it finishes, so a crash
  or the budget cap loses nothing. Rerunning the same run id reuses finished
  runs and retries failed ones.
- **Budget stop (D16):** the cap is checked before each new run. With no cap
  set, nothing runs at all.
- **Run record:** each run id records the git commit and the full config
  (minus the API key), so any number in the report can be traced to exactly
  the code and settings that produced it.

**The measures** (`eval/measures.py`) are each a plain function of a saved
run, matching the proposal's table one for one:
- recall in the top 20, plus the count of cited patents outside the
  collection;
- hit rate;
- quote accuracy, re-checked here rather than trusting the agent's own flag;
- blocker accuracy;
- citation accuracy, through Karan's checker;
- time and cost per run.

Two decisions you approved shape the numbers:
1. PatentAshikk's recall counts Search's ranks 1–20 only. Patents the Red
   Team's extra search adds are reported in a separate column.
2. A run that names no blocker counts as a miss.

Where a measure doesn't apply, it says "n/a" instead of a number. Keyword
search has no quotes, blocker or report. The Report Writer is still a stub,
so citation accuracy for PatentAshikk waits. It turns on by itself when
Siddharth's real agent replaces the stub, with no harness change.

**The human-judged measures** (`eval/sheets.py`):
- **Feature-match accuracy:** a seeded sample of 15 matches per domain.
- **Valid misses:** up to 5 found-but-not-cited patents per case.

Both are exported as CSV sheets, one per case owner (the four sheets Stage 4
expects), and read back into the report once they're labelled. Siddharth's
usefulness ratings are read from `results/usefulness_ratings.csv`. The sheets
quote patent text, so they live in DATA_DIR, outside git.

**The two honesty checks:**
- The memorization check (proposal 5.5) asks the model, with no tools, to
  name prior art from memory, and counts how often it names a real cited
  patent.
- The overlap check runs every rewrite against its patent's full claims.

**The report** (`eval/report.py`) writes `results/<run id>/`:
- per-case and per-domain CSVs;
- `summary.md`, with every section the proposal asks for, plus a list of
  every failed, skipped or incomplete run.

### Known limitations and failure cases

- **Never run against the real model here.** Everything is tested offline
  with fake models and fixtures. The first real run on your machine is its
  first true test: start with `--cases` on 2–3 cases.
- **Single-model cost grows each step.** `llm.py` takes one message, so the
  whole transcript is resent every step. The 10-step cap bounds it. The cost
  test should include this baseline before you set D16.
- **The budget check is between runs.** One run can overshoot the cap; the
  cap stops the next one. A run that crashes records cost 0 even if it made
  model calls first.
- **Citation accuracy depends on a docstring.** It detects the stub through
  the word "STUB" in `report_writer.py`'s docstring. Siddharth's real version
  must not contain that word in its first docstring (it naturally won't).
- **The ratings file format is my proposal:** `case_id, rater, rater_type,
  rating, comments`. Siddharth should use it or tell me his.
- **The memorization check can't see cited patents outside the collection**,
  because we only know those by count, not number.
- **Examiner citations are an incomplete answer key.** A "miss" may be a good
  patent the examiner didn't cite, which is exactly what the valid-misses
  sheet measures.
- **No sampling control.** Model output varies between fresh run ids. Reuse
  keeps one run id stable, but a new run id will give slightly different
  numbers.
- **A shared retriever is swapped in during PatentAshikk runs.** To avoid
  reloading the index 60 times, the harness temporarily gives the Search and
  Red Team agents the already-loaded retriever, and restores them after each
  run.
- **Hamdan's `load_patents` fails on an empty list.** The harness guards
  against it; his own agent already does.

### Five questions the professor could ask, with answers

1. **How do you know the multi-agent design is worth it, rather than one
   good prompt?** That's exactly what the single-model baseline tests. Same
   collection, same search tool, same date cutoff, same quote checker, scored
   by the same code. The only difference is one model doing everything versus
   specialized agents with checks between them. If PatentAshikk doesn't beat
   it, the report says so. The summary shows every system side by side, per
   case and per domain.

2. **How do you stop the answer leaking into the search?** Three layers.
   - The cutoff is the test patent's own filing date, applied in code before
     ranking. Search can never return the test patent or anything filed
     later, and the end-to-end test checks it.
   - Rewrites are written from the abstract only, and the overlap check flags
     any that copy claim wording.
   - A model may still *remember* patents, so the memorization check asks it
     with no tools and reports how often it names a cited one.

3. **Why report both a mean recall and a pooled recall?** Mean recall gives
   every case equal weight. Pooled recall counts every cited patent equally,
   so a case with 60 cited patents dominates it. Showing both makes it
   obvious when one unusual case drives the average. I also count patents
   found only by the Red Team's extra search separately, so "top 20" means
   Search's top 20 for every system.

4. **What stops the harness from making up a number when a measure doesn't
   fit?** Every measure returns "none" when it doesn't apply, and the report
   writes "n/a". Keyword search has no quotes or blocker, so those are n/a
   for it. An agent that's still a stub isn't scored. A hand-checked measure
   with no labels yet says "not labelled yet". Nothing is estimated or filled
   in.

5. **How do you keep costs and results under control?** A budget cap from
   the cost test is checked before every run. Without one, nothing runs. Every
   run is saved, so rerunning resumes rather than repaying. Each run id
   records the git commit and config, so a number in the report can be traced
   to the exact code and settings behind it.

### Fix: lean keyword index (2026-11-23)

What broke: `build_index.py` embedded all 128,999 patents (about 20 min on
Kapil's Mac), then ran out of memory while building the BM25 index, before
anything was saved.

What changed, in plain English:
1. `KeywordIndex` in `retrieval.py` stores, for each word, the list of
   patents that contain it and how often. Nothing else. Scoring a query
   touches only the patents that contain the query words.
2. The build reads one patent's text at a time, counts its words, keeps the
   counts and throws the text away.
3. `build_index.py` writes the embeddings to disk the moment they exist. If
   anything later fails, the rerun skips straight to the keyword step. The
   cache is deleted after a full successful save.
4. `load_collection` reads the parquet file in batches of 2,000 rows, so the
   raw rows and the records are never both fully in memory.

Likely questions:
1. *Did search results change?* No. Same formula and constants (k1 1.5,
   b 0.75, idf floor 0.25 x mean idf). Checked against the old library
   before removing it.
2. *Why write your own BM25 instead of another library?* CLAUDE.md asks
   before any new dependency, and the inverted index is about 80 lines of
   numpy. The formula is pinned by a hand-computed test.
3. *Why not just buy more RAM or use a cloud machine?* The project must run
   on a teammate's laptop. 16 GB for a keyword index over 129k documents was
   a design flaw, not a hardware limit.
4. *What if the old index folder is still there?* Loading it fails with a
   message to rerun `build_index.py`; it is never used by mistake.
5. *Is the embedding cache a risk of using stale vectors?* It is reused only
   if the model name and the full list of patent ids match exactly.

### Fix: single-model baseline output limit (2026-11-23)

What broke: in the v1 pilot (2 cases, Haiku), the single-model baseline
stopped without a final answer in 3 of 4 runs ("4 steps, final=False, 1
errors"). Every model call used a 2,048-token output limit. The baseline's
final answer holds features, up to 20 candidates, every match with a quote
and the report, so on a 6 or 7 feature case it was cut off mid-JSON,
rejected, retried, cut off again, and recorded as an error. That would make
the baseline lose on a technicality and flatter PatentAshikk.

What changed:
1. `PATENTSCOUT_SINGLE_MODEL_MAX_OUTPUT_TOKENS` (default 8192) in config;
   the baseline asks for it on every call. The agents keep 2,048.
2. `llm.py` logs a warning whenever the API reports the reply was stopped by
   the token limit, so a truncated answer is visible in the run log.
3. `parse_action` now reads JSON objects one at a time and takes the last
   valid action, the same rule as Comparison's parser after Hamdan's fix.
   Both systems get equally forgiving parsing.
4. The eval summary has a new section, "Runs that finished with recorded
   errors". The pilot summary said "Failed, skipped or incomplete runs:
   None" although 3 baseline runs had no answer: those runs finish (status
   done) and score 0, so the old section never listed them. Now each such
   run is listed with its error counts by agent and the first message.

Likely questions:
1. *Doesn't a bigger limit cost more?* Only for tokens actually written.
   A long final answer is a few thousand output tokens, a fraction of a cent
   on Haiku.
2. *Why not raise the limit for every agent?* No agent hit it in the pilot
   and each agent's owner sets its own call. The warning shows if one does.
3. *Is it fair to give the baseline the same parser as PatentAshikk?* That is
   the point: differences in results should come from the design, not from
   one system being stricter about formatting.

### Fix: default output limit for every agent (2026-11-23)

What v1 showed: the cut-off warning added the same day fired in Comparison
and Report Writer, not only in the baseline. Every agent still used a
2,048-token output limit. On claims text with 7 or 8 features, Haiku
sometimes writes its reasoning first and runs out before or inside the
JSON. In v1 that dropped 12 patents from comparison tables (case 12463249
lost 5) and cut off Report Writer 4 times. Recall@20 was not affected (it
comes from Search, before Comparison); blocker accuracy, quotes and reports
were.

What changed: `PATENTSCOUT_LLM_MAX_OUTPUT_TOKENS` (default 8192) in config;
`llm.complete` uses it whenever an agent passes no limit. No agent code
changed. The v1 results are kept as they are: they record this failure, and
it is fixed before the full evaluation.

Likely questions:
1. *Does a higher limit cost more?* Only tokens actually written are billed.
   Answers that used to be cut off now finish, so a few hundred extra
   output tokens per affected call, fractions of a cent on Haiku.
2. *Why not tell the model to skip its reasoning instead?* That is a prompt
   change in each agent owner's files; worth doing, but the limit was the
   cause of the dropped patents and is one setting in our shared wrapper.

## Version one evaluation (v1, 2026-11-23)

### What ran
10 cases (D13: 4 chemistry, 3 electronics, 3 medical) x 3 systems (keyword,
single model, PatentAshikk) x 2 phrasings (all claims, plain-English
rewrite) = 60 runs, on `claude-haiku-5-5`, commit `26b1e9a`, total cost
$0.97 against a $5 cap. To save time the 10 cases ran as two parallel halves
of 5 into the same run id, then one `report` command built the summary over
all 10. Side effects, both handled: `run_info.json` lists only the half that
finished last (the summary and CSVs cover all 10), and each half wrote the
hand-check sheets for its own cases, so the sheets were deleted and
regenerated from all 10 cases before anyone labelled them.

### What it found
| Pooled recall@20 | keyword | single model | PatentAshikk |
|---|---|---|---|
| claims | 28% | 22% | 14% |
| rewrite | 21% | 19% | 9% |

- PatentAshikk finds about half as many examiner-cited patents as plain
  keyword search, in every domain and on both phrasings.
- Its quotes and citations are 100% verified (the single model: 95 to 98%),
  and the code checks caught and removed patent numbers named without a
  citation. Memorization check: 0 of 20 answers named a cited patent.
- Blocker accuracy is low for every system (20 to 30%).
- Cost per run: PatentAshikk about $0.04 and 3.5 minutes; keyword free.

### Why (failure review leads)
1. Search never queries with the invention as a whole: only each feature's
   short search terms, fused afterwards. Keyword search runs exactly the
   query PatentAshikk never runs.
2. Ishaan's term check: the Feature Parser paraphrases exact formulas, codes
   and ranges (0 of 11 kept on case 12463249), which keyword search needs.
3. Every agent used a 2,048-token output limit; Comparison dropped 12
   patents and Report Writer was cut off 4 times (fixed in PR #30).
4. Rewrite overlap flagged 3 rewrites above 40% (12347881 59%, 12143776 46%,
   12422494 42%); their owners revise them before the full run.

### Limitations of v1
- 10 cases and one run each; model output varies between fresh runs, so a
  one-patent difference on one case can be noise. Pooled numbers over 58
  cited patents per phrasing are the ones to quote.
- Recall counts only examiner citations inside our collection (58 of 84);
  a patent the examiner did not cite can still be relevant (the valid-misses
  sheets measure that).

### Likely questions
1. *Why is the multi-agent system worse than keyword search?* Its search
   only used per-feature queries built from paraphrased features; v1 found
   that and the full run tests the fixes. It is still the only system whose
   every quote and citation is verified.
2. *Isn't comparing on the same 10 cases after fixing them biased?* The
   fixes target mechanisms found in v1 (lost terms, no whole-text query,
   token limit), not case-specific tuning; the full run adds 20 new cases.
3. *Why run two halves in parallel?* Half the wall time at the same cost;
   two processes stay under the API's per-minute limits.
4. *Is $0.97 the real cost?* It is summed from every call's token counts at
   the Haiku 5.5 price for prompts up to 100,000 tokens. A call above that
   is billed at five times the rate, which our flat price config does not
   model; the largest prompt in v1 is checked before this is quoted.
5. *What does "Runs that finished with recorded errors" mean?* Runs that
   were scored but where an agent recorded a problem, such as a patent
   dropped from the comparison table; listed so no failure is hidden.

### Change: Search adds the whole invention text as a query (2026-11-23)

What v1 showed: PatentAshikk found 13 of 116 cited patents in its top 20
(claims and rewrite runs together), plain keyword search 28. Search only
ever queried each feature's short search terms, never the description as a
whole, which is the one query keyword search runs.

What changed:
1. Search runs the whole invention text once through the same combined
   keyword + meaning-based search, with the same date filter.
2. That list joins the per-feature lists in weighted reciprocal rank fusion
   with `PATENTSCOUT_SEARCH_FULL_TEXT_SHARE` of the total weight (0.5: the
   whole description counts as much as all features together; 0 turns it
   off). The value was fixed as that design rule before testing, not tuned.
3. The top 20 first keeps, for each feature, its result with the best fused
   score, then fills the remaining places by fused score. Without this step
   the whole-text results crowded 62 features out of the top 20, which would
   have triggered query rewrites and the D11b early stop in most cases.

Evidence (free check, no model calls): Search rerun on the features saved
by all 20 v1 PatentAshikk runs, before and after, on the real index.
| | cited in top 20 (of 116) | features uncovered |
|---|---|---|
| v1 as run | 13 | 0 |
| new code, share 0 | 13 | 0 |
| new code, share 0.5 | 27 | 0 |
| keyword baseline | 28 | n/a |
Share 0 reproduces v1 exactly, so the reservation step alone changes
nothing and the gain comes from the whole-text query. It gained on 6 runs
and lost one patent on 3 (11938327 rewrite, 12347881 rewrite, 12479330
claims). The check used the same 10 cases v1 used for diagnosis; the full
run adds 20 new cases. The largest prompt in v1 was 24,910 tokens (single
model), under Haiku's 100,000-token price tier, so the v1 cost of $0.97 is
exact.

Likely questions:
1. *Isn't PatentAshikk now just keyword search?* On recall it now matches
   keyword search instead of trailing it by half; on top it adds per-feature
   coverage, a verified-quote comparison, a blocker and a cited report.
2. *Why 0.5 and not a tuned value?* Tuning on these 10 cases would overfit
   the evaluation; 0.5 is a stated design rule, and 0 restores v1.
3. *Why reserve a place per feature?* The proposal requires Search to cover
   every feature; without the reservation, coverage collapsed.

## Stage 4: Full evaluation (run `full`, 2026-11-23)

### What ran
All 30 cases (10 chemistry, 10 electronics, 10 medical) x 2 phrasings
(claims, plain-English rewrite) x 3 systems = 180 runs, on
`claude-haiku-5-5`, total cost $2.54 against an $8 cap. All 180 finished;
results are in `results/full/`. To fit in one evening the three domains ran
in three terminals at once into the same run id, then one `report` command
built the summary over all 30. Before the run, every v1 fix was merged:
whole-invention query in Search (PR #32), exact identifiers kept by the
Feature Parser (PR #27), 8,192-token output limits (PRs #24 and #30),
JSON-only prompts for Comparison and Report Writer (#33, #38) and the five
rewrites that were over the overlap limit (#36, #39, #40).

What happened during the run, all handled:
- The API credit ran out part way through. Those runs were saved as
  finished with a "credit balance is too low" error, so the harness would
  have reused them. I deleted exactly those 27 run files (matched on that
  error text), topped up the credit and reran them; no credit error remains.
- The summary shows commit `fff887e-dirty`. The code is exactly `fff887e`
  (pushed); "-dirty" only means untracked result files were in the folder
  when the reruns started.
- `run_info.json` lists 10 cases and the start time of the last terminal
  only; the summary, the CSVs and `spent_usd` cover all 30 (the budget is
  counted across the run id).
- The hand-check sheets were deleted and regenerated over all 30 cases
  before anyone labelled them, for the same reason as in v1.

### Measures audit (proposal 5.2)
| Measure | Value or n/a |
|---|---|
| Recall in top 20, plus cited patents outside the collection | value for every run; 55 of 209 cited patents are outside the collection |
| Hit rate | value for every run |
| Quote accuracy | value for single model and PatentAshikk; n/a for keyword search (no quotes) |
| Feature-match accuracy | from the 45-row hand-labelled sample (PatentAshikk only: it is the Comparison agent's measure) |
| Blocker accuracy | value for single model and PatentAshikk; n/a for keyword search (no blocker) |
| Citation accuracy | value for single model and PatentAshikk; n/a for keyword search (no report) |
| Valid misses | from the 150-row hand-checked sample |
| Time and cost per report | value for every run |
| Report usefulness | 1 to 5 ratings of 3 sample reports, from team members (see limitations) |
Extra checks, not in 5.2 but needed to trust it: memorization (0 of 60
answers named a cited patent without tools), rewrite overlap (all 30 under
40%), challenge cases (4 of 4 passed: two vague inputs stopped early, two
planted instructions changed nothing).

### What the numbers show
Pooled recall@20 over the 154 cited patents inside the collection:
| | keyword | single model | PatentAshikk |
|---|---|---|---|
| claims: cited found | 40 (26%) | 37 (24%) | 42 (27%) |
| rewrite: cited found | 26 (17%) | 32 (21%) | 31 (20%) |
| hit rate claims / rewrite | 57% / 47% | 57% / 43% | 60% / 53% |
| quote accuracy | n/a | 99% / 97% | 100% / 100% |
| citation accuracy | n/a | 98% / 96% | 100% / 100% |
| blocker accuracy claims / rewrite | n/a | 40% / 27% | 33% / 33% |
| minutes / cost per run (claims) | 0.01 / $0 | 0.38 / $0.009 | 3.27 / $0.038 |

1. **Finding patents: PatentAshikk matches the baselines, it does not beat
   them.** The differences are 1 to 5 patents out of 154, within what one
   fresh run can change.
2. **On claim text PatentAshikk is effectively keyword search.** It found
   the same number of cited patents as keyword search on 29 of 30 cases
   (two more on the other, 12355112). The whole-invention query added in PR #32 is
   what brings those patents in, and claim text is exactly what keyword
   search is good at. The agents' own per-feature searching adds little
   there.
3. **On plain-English rewrites, the realistic input, it adds something.**
   31 cited patents vs 26 for keyword search (more on 6 cases, fewer on 3,
   same on 21), about level with the single model (32).
4. **Where it clearly wins is trust.** It is the only system whose every
   quote and every citation is verified (100%); the single model's
   unverified output had 1 to 4% wrong quotes and citations.
5. **Where it loses.** The single model names the examiner's patent as the
   blocker more often on claims (40% vs 33%, 12 vs 10 cases); PatentAshikk is
   better on rewrites (33% vs 27%). The single model also has higher recall
   on chemistry claims (47% vs 37%). PatentAshikk costs about 4 times the
   single model and takes 3 minutes instead of 20 seconds.
6. **Before and after, same 10 v1 cases.** PatentAshikk recall 14% to 28%
   (claims) and 9% to 22% (rewrite); keyword search unchanged (28%, 21%),
   so the cases did not get easier. The honest reading of point 2: the
   fixes brought PatentAshikk up to keyword level, they did not take it
   past it. The fixes landed together, so the gain cannot be split exactly
   between them; the free Search check in the previous section attributes
   most of it to the whole-invention query.
7. **Electronics is hard for every system** (5 to 15% recall). It is not
   because more of its cited patents are outside the collection (17 of 78,
   fewer than medical's 33 of 83); we have not diagnosed the cause.
8. **Errors.** 1 of 180 runs recorded an error: Report Writer on 12431717
   (claims) gave invalid JSON twice; the case went to `awaiting_review`
   as designed, nothing crashed.
9. **Hand-checked measures.** Feature-match accuracy 89% (40 of 45 sampled
   Comparison verdicts judged correct). Valid misses 41% (62 of 150 sampled
   patents that PatentAshikk found and the examiner did not cite were judged
   relevant), so recall against examiner citations alone understates how
   useful the results are. Report usefulness 3.7 of 5 (15 ratings: 5 team
   members x 3 reports; chemistry 4.0, medical 3.8, electronics 3.4).
   Raters noted that a verified quote can still back a wrong verdict (two
   partial verdicts on the chemistry report) and questioned the medical
   blocker: quote accuracy shows a quote exists, not that the verdict built
   on it is right.

All of this is limited to these 30 cases.

### Known limitations
- One run per case and phrasing; model output varies between runs, so
  per-case differences of one patent can be noise.
- The answer key is examiner citations only. A relevant patent the examiner
  did not cite counts as a miss; the valid-misses sample estimates how
  often that happens.
- Hand-check labels were drafted with AI and reviewed row by row by the
  case owners (all 195 rows carry a review note), who also wrote the cases. That can bias the labels towards
  agreeing with the system; the sheets record the reviewer for every row.
- Usefulness ratings come from team members, not from classmates or a
  patent professional as the proposal planned, so they are not independent;
  and the three rated reports are the best PatentAshikk run per domain, so
  an average report would likely rate lower.
- v1 ran on November 23, three days after the proposal's November 20 date;
  the documented change still came before the full run.
- The 0.5 whole-text share was set as a design rule before testing and not
  tuned; a different share could trade claims recall for feature coverage.

### Five likely questions
1. *Is PatentAshikk better than keyword search?* Not at finding patents
   from claim text: there it finds the same ones. On plain-English input it
   finds a few more, and it is the only system that verifies every quote and
   citation, compares feature by feature, names a blocker and writes a
   cited report. Those are what the extra cost buys.
2. *Then why not just use keyword search?* Keyword search returns a list,
   not an answer: no feature comparison, no quotes, no blocker, no report.
   And on plain-English input, which is how inventors write, it finds less.
3. *Why does the single model beat you on blocker accuracy?* On claims it
   is 12 vs 10 cases out of 30, a small gap that could change on a rerun;
   on rewrites PatentAshikk is ahead by the same margin. Neither is good
   enough to trust without the reviewer, which is why a human approves
   every report.
4. *Did fixing the system on the v1 cases bias the result?* The fixes
   target mechanisms (no whole-text query, lost identifiers, cut-off
   output), not cases, and the full run adds 20 cases v1 never saw. The
   keyword baseline staying flat on the v1 cases shows they did not get
   easier.
5. *Are the costs real?* They are summed from every call's token counts at
   Haiku 5.5's price for prompts up to 100,000 tokens; the largest prompt
   measured was 24,910 tokens, so no call reaches the higher price tier.

## Generated graph diagram (2026-12-04)

`python scripts/draw_graph.py` writes `docs/langgraph.md`: the agent graph
as LangGraph compiles it, drawn as a Mermaid flowchart that GitHub shows as
a picture. It reads the nodes, edges and the interrupt from
`build_graph()`, so nothing in it is drawn by hand. It needs no model, data
or key. `tests/test_draw_graph.py` checks the structure (five agents in
order, early-stop routes from the first four, the pause before the
reviewer) and that the committed page matches what the script writes now,
so the page cannot drift from the code.

Likely question: *How do we know the architecture diagram matches the
code?* The generated page comes from the compiled graph itself, and a test
fails if the two differ; Karan's `docs/architecture.png` shows the same
routes plus what each step checks in code.
