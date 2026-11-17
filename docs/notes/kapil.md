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
