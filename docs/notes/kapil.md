# Kapil's notes

## Stage 1: Foundation (2026-11-17)

### What I built and why, in plain English

The foundation is a complete skeleton of PatentScout that runs end to end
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
projection of what 60 PatentScout runs would cost, which is the number you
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
- **Speed.** `rank_bm25` scores every document in Python. A full claim-text
  query over ~100k patents may take a few seconds. That's fine for 60 runs,
  but it would be slow for a live demo on the full collection.
- **Memory.** `build_index.py` loads the whole collection at once. Large D1
  collections may need several GB of RAM.
- **Pickle.** The BM25 index is saved with pickle. That's safe only because
  we load our own files from DATA_DIR. Never load an index someone sends you.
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
