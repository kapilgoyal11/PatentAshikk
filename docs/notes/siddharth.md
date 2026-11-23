# Siddharth's notes

## Stage 1: Report Writer (2026-11-23)

### What I built and why, in plain English

The Report Writer is the last agent before the human reviewer. By the time it
runs, the other agents have broken the idea into features, found candidate
patents, compared them feature by feature with checked quotes, and named the
patent most likely to block the idea. The Report Writer turns that into a
short novelty report a reviewer can read in a minute: a few plain-English
statements, each backed by a citation to a real patent, a claim number and a
quote that was checked against the claim text.

The main risk with an AI writing this report is that it makes things up: a
patent number that does not exist, a quote that is not in the patent, or a
sentence like "this idea is patentable" that we are not allowed to say. So the
design keeps the model away from anything that has to be exact:

1. **Code builds the evidence list.** Only comparison rows whose quote was
   already verified by Hamdan's quote checker go in. Each gets a label, E1, E2
   and so on, ordered with the Red Team's top patent first.
2. **The model writes the sentences and cites labels, not patents.** It
   answers in JSON: each statement has its text and the labels that support
   it. Code then turns each label into the real citation. The model never
   types a patent number into a citation or a quote, so it cannot invent one.
3. **Code checks every statement.** A statement passes only if it cites at
   least one known label, every citation passes Karan's citation checker and
   traces back to a quoted passage, its text names no patent number it does
   not cite, it has no quotation marks of its own, and Karan's
   `contains_legal_opinion` finds no legal opinion in it.
4. **One second chance.** Statements that fail are sent back to the model
   once, with the reasons. After that, a statement that still fails is removed
   and the removal is logged on the case. If a statement still gives a legal
   opinion, it is removed and the case is flagged for the reviewer.
5. **Code adds what must never change.** The limitations text is the fixed
   text in `state.py` (missing results do not prove novelty, U.S. English
   patents only, no foreign patents or papers, a draft for a reviewer). The
   status is always `draft`; only the reviewer can approve or override it.

If the model's answer cannot be parsed even after one retry, or the model call
fails, code writes plain statements straight from the evidence table, for
example "Patent X has verified claim text that covers F1." These pass the same
checks, so the reviewer still gets a cited report. A model failure also marks
the case `needs_review`.

`render_markdown` turns a case's report into markdown: numbered findings with
citation markers, the citation list with the verified quotes, and the
limitations. The review screen and the sample reports will use it.

### Rubric rows this supports

- 2, agentic thinking: feedback loop (failed statements sent back once) and
  human oversight (flag for the reviewer, draft status).
- 3, technical execution: errors recorded on the case, no crash, bounded calls.
- 4, evaluation: the citation accuracy measure now applies to PatentScout,
  because the agent is no longer a stub.
- 5, safety: no invented patents or quotes, no legal opinion, fixed
  limitations, untrusted text fenced.

### Files

- `patentscout/agents/report_writer.py`: the agent and `render_markdown`.
- `prompts/report_writer.md`, `report_writer_user.md`, `report_writer_retry.md`,
  `report_writer_fix.md`: the system prompt, the case message, the invalid-output
  retry and the re-ask.
- `tests/test_report_writer.py`: 21 offline tests.
- Shared files changed, flagged in the pull request: `tests/conftest.py`
  (a fake Report Writer fixture), `tests/test_graph.py` and `tests/test_run.py`
  (use it), `tests/test_eval_measures.py` (its stub check now sets the stub
  docstring itself), `scripts/run_challenge_cases.py` and
  `tests/test_run_challenge_cases.py` (pass the model and collection into the
  Report Writer, and answer it in the fake model).

### Model calls

At most 4 per case with the D10 limits: the draft, plus one retry if the
output does not parse, and the same again for the one re-ask round. A case
with no verified quote makes no model call and gets a report with only the
limitations.

### Known limitations and failure cases

- The legal-opinion check is a word list (Karan's). A legal opinion phrased
  without those words, such as "you are clear to make this", would not be
  caught by code. The prompt forbids it and the reviewer reads every report.
- A statement can cite a real, verified quote and still describe it badly, for
  example say "covers" where the evidence row says "partial". Code checks that
  the evidence exists, not that the sentence summarizes it fairly. The
  reviewer sees the quotes next to the statements.
- The prompt asks for 3 to 8 statements; code does not enforce the count.
- The table fallback is accurate but plain, and with many patents it is longer
  than a model-written report.
- If the collection file is missing, nothing can be verified, so the report
  has no statements and the case is marked `needs_review`.

### Five questions the professor could ask

1. **How do you stop the model from inventing a patent or a quote?**
   It never writes them. It cites labels from a list that code built from
   verified comparison rows, and code fills in the patent, claim and quote.
   Every citation then goes through the citation checker anyway.
2. **What happens when the model writes something that breaks a rule?**
   The statement is not added. All failing statements go back to the model
   once with the reasons. Anything still failing is removed and logged; a
   legal opinion that survives also flags the case for the reviewer.
3. **Why is the limitations text written by code and not the model?**
   It is a fixed safety disclaimer from the proposal. If the model wrote it,
   it could weaken or drop it. Code adds the same text to every report, and a
   test checks it cannot be changed by the model's answer.
4. **How many model calls does a report cost, and why is that bounded?**
   At most 4: one draft, one re-ask, and one retry each for unparseable
   output. The limits come from config (D10), so there is no open loop.
5. **What does the reviewer see if the model is down?**
   A report written by code from the evidence table, with the same verified
   citations and limitations, and the case marked `needs_review` with the
   error, so the reviewer knows it was not model-written.
