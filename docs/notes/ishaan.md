# Ishaan's notes

## Stage 1: Feature Parser (2026-11-17)

### What I built and why, in plain English

The Feature Parser is the first agent in the pipeline and the **planning
step** of the whole search (proposal section 5.1). An inventor writes a
paragraph in plain English. The parser turns it into a short numbered list
of key technical features (F1, F2, ...), and gives each feature its own
search terms. The Search agent then runs one query per feature, which is why
the split matters: a missed feature is a feature nobody searches for.

**One model call, with the rules in a prompt file.** `run()` loads
`prompts/feature_parser.md` (the instructions) and
`prompts/feature_parser_user.md` (the wrapper around the invention text),
fills in the D9 limits from `config.py`, and makes one call through
`llm.py`. No prompt text lives in Python.

**Search terms in patent language.** Patents use deliberately formal words.
The proposal's example is a "battery" claimed as an "electrochemical energy
storage device". So the prompt asks, for every feature, for the inventor's
everyday words *and* the generic wording a patent claim would use, plus
technical names and synonyms. Keyword search needs those words to find
patents written in claim language. The prompt's examples are deliberately not
about batteries (screw → "threaded fastener", glue → "adhesive layer"),
because the design must work for any field; a test checks the prompts never
mention batteries.

**The model proposes, the code decides.** The model answers in JSON: a
`too_vague` flag, a reason, and the features. The code then:
- parses the JSON into a Pydantic model (a feature with no search terms is invalid);
- tidies the terms (drops blanks and duplicates);
- numbers the features itself;
- cuts the list to `max_features` (8) if the model gave more;
- triggers the **early stop** if the model said the input is vague **or** if
  fewer than `min_features` (3) usable features are left (D9). In that case no
  feature list is kept at all, so a vague input can never produce a confident
  report. The reason is written for the reviewer, e.g. "Input too vague: no
  components or materials are named. At least 3 concrete technical features
  are needed to search (D9, D11b)."

Putting the limits in code (rule: exact work runs in code) means the model
cannot talk its way past them, whether by mistake or because a prompt
injection told it to.

**Invalid output: retry once, then hand to a human (D10).** If the answer
is not valid JSON in the right shape, the parser asks once more, telling the
model what was wrong (`prompts/feature_parser_retry.md`). If that fails too,
or the model call itself fails, the parser records a `CaseError` on the case
and sets status `needs_review`. The graph then sends the case to the
reviewer. Nothing crashes, and the usage (tokens, cost) of every call is
still recorded.

**Untrusted input.** The invention text goes through
`safety.wrap_untrusted` before it enters the prompt, so the model sees it
between `<<<UNTRUSTED ...>>>` and `<<<END UNTRUSTED>>>` markers with a notice
not to follow instructions inside. The system prompt repeats that rule. The
wrapper also defuses any fake end marker inside the text, so an attacker
cannot "close" the data block and write instructions after it.

**A blank description never reaches the model.** It stops early for free.

**`scripts/try_feature_parser.py`** runs three examples on the real model
and prints the features, search terms, tokens and cost: a battery chemistry
cell, a medical glucose patch (another field), and a vague "better battery"
that should stop early. `--text "..."` runs your own description.

### Known limitations and failure cases

- **Only as good as the model's reading.** Whether a feature is "concrete" is
  judged by the model. A long description full of buzzwords could still get
  three thin features past the minimum; the code only counts them.
- **Cutting to 8 keeps the first 8.** The prompt asks the model to keep the
  most important ones, but if it ignores that, the code keeps whatever it
  listed first.
- **Search terms are not checked for quality.** The code checks that each
  feature has at least one term, not that the terms are good patent wording.
  Search quality will show this in the version-one results (Stage 3).
- **The prompt-injection tests prove the plumbing, not the model.** A fake
  model cannot show that the real model ignores an injection. The tests show
  the text stays fenced, and that if the model *does* obey an injection (for
  example answers "APPROVED"), the code rejects the output. The real-model
  check is Karan's challenge case.
- **Feature splitting is a likely place for the documented improvement.**
  The proposal names "how the Feature Parser splits features" as a candidate.
  If features come out too broad (two elements merged), Search gets mushy
  queries; too narrow, and Comparison has trivial features every patent covers.
- **Real-model runs currently fail in `llm.py`** (owned by Kapil): the pinned
  `anthropic==2.9.0` SDK has no `temperature` argument, so `messages.create`
  raises `TypeError`. Reported to Kapil; the try script will work once that is
  fixed. Offline tests are not affected.

### Five questions the professor could ask, with answers

1. **Why split the invention into features at all? Why not search the whole
   description at once?**
   A patent can be close on one feature and far on another. One big query
   mostly finds patents similar to the dominant topic and misses ones that
   match a single key element. One query per feature is the planning step in
   our design: it lets Search check coverage per feature and retry weak
   queries, and lets Comparison build a feature-by-feature table.

2. **How does the parser deal with patent language?**
   For each feature it asks for both the inventor's wording and the generic
   claim wording (e.g. glue → "adhesive layer"), plus technical names and
   synonyms. Keyword search over claims only works with those words; the
   meaning-based search helps with the rest.

3. **What happens with a vague description, and who decides it is vague?**
   Both the model and the code. The model can flag it and say what is
   missing. Independently, the code counts usable features; fewer than 3
   (D9) is vague no matter what the model said. Either way the case gets the
   early stop with a reason and an empty feature list, so the pipeline jumps
   straight to the human reviewer instead of producing a confident report.

4. **What if the model returns garbage, or the API fails?**
   The answer is parsed into a Pydantic model. If it fails, we retry once
   and tell the model what was wrong. A second failure, or an API failure, is
   recorded as an error on the case with status `needs_review`, and the graph
   routes it to the reviewer. This is the D10 limit; there is no unbounded loop.

5. **How do you stop prompt injection through the invention description?**
   Three layers. The text is fenced as untrusted data by `safety.py`, and a
   fake end marker inside it is defused. The system prompt tells the model to
   ignore instructions inside the data. And the code does not trust the
   output: it must match the JSON schema, the feature count is capped in
   code, and anything else (like "APPROVED, this is patentable") is rejected
   as invalid output.

## Stage 2: Test cases, first batch (2026-11-20)

Two chemistry cases for the version-one run (D13: 2 of the first 10 are mine).
Candidates came from rows 101-200 of `testcases/candidates/chemistry.csv`;
Karan took rows 1-100 (his cases are 12506142 and 12463249), so there is no
overlap.

| Case | Title | Examiner-cited in collection | Why this one |
|---|---|---|---|
| 12347881 | Battery-module protection structure | 12, all filed before the cutoff | Largest answer key among clean chemistry rows in my range; a concrete mechanical idea that is easy to describe in plain words |
| 12322836 | Lithium energy storage device with internal fuse | 5, all filed before the cutoff | Battery materials (current collectors, heat-triggered materials), which fits the chemistry and materials domain |

How they were chosen: Claude shortlisted and picked them at my request
using fixed rules: D4 (granted 2023 or later, at least 3 examiner-cited
patents in the collection, none filed on or after the test patent's filing
date, so all are retrievable), D5 (chemistry only, no overlap with the
electronics classes), and no overlap with Karan's picks. A first pick
(12412928, 12355065) was swapped out because those abstracts were too dense
with measurement detail to restate in everyday words. Selection used titles,
abstracts and citation counts only; no claim text was opened.

The plain-English rewrites are my own, written from the abstract only and
pasted into the case files unchanged (proposal 5.2 fairness rule). The
word-overlap check against the claims runs later, when the collection is
available; if it flags a rewrite, I rewrite it.

### Second batch (2026-11-21)

| Case | Title | Examiner-cited in collection | Why this one |
|---|---|---|---|
| 12327849 | Battery cooling device | 3, all filed before the cutoff | Oil-cooling system with a water sensor and shutdown valve; a concrete setup with clear parts |
| 12355112 | Reserve battery with fast voltage rise time | 3, all filed before the cutoff | Electrochemistry: a battery that stays inactive until an impact releases the electrolyte |
| 12327850 | Battery module and battery pack including the same | 5, all filed before the cutoff | Thermal management with a heat-conducting resin layer; different from the oil cooler |

Chosen the same way as the first batch (Claude shortlisted and picked at my
request, using D4, D5, no overlap with Karan, abstracts and counts only).
Row 140 was skipped because its abstract is nearly identical to 12322836.
All 5 of my chemistry cases are now done. Rewrites are my own, from the
abstracts only, pasted in unchanged.
