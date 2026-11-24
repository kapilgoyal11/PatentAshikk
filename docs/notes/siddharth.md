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

## Stage 2: Review screen, checkpoints, integration (2026-11-23)

### What I built and why, in plain English

The proposal promises a human in charge: nothing PatentScout produces is final
until a reviewer approves it. The graph already pauses every case just before
its `review` step. This stage gives the reviewer a place to see those paused
cases and decide.

There are two parts:

1. **The review desk** (`patentscout/review/desk.py`) holds all the logic and
   has no screen code, so it can be tested. It:
   - lists every paused case as a **queue**, most urgent first: agent failures
     or flagged cases ("needs attention"), then early stops (checkpoint 1),
     then draft reports awaiting approval (checkpoint 2), each with the reason
     in plain words;
   - builds the **case view**: invention text, cutoff date, early stop, errors,
     features, top candidates, Hamdan's comparison table with the verified
     quotes, the Red Team finding, my draft report, and the decision;
   - saves the reviewer's **decision** (approve or override, name, notes, time)
     as a `ReviewDecision` and resumes the graph from its checkpoint, so the
     case completes and the report becomes approved or overridden. An
     override must have notes, and a case cannot be decided twice;
   - **submits a new invention** and runs it end to end until it pauses.
2. **The screen** (`patentscout/review/app.py`, Streamlit) is a thin layer on
   top, with three pages: Review queue, Finished cases, New case. Start it with
   `python -m streamlit run patentscout/review/app.py`.

The desk uses the same checkpoint file as Kapil's run command
(`DATA_DIR/checkpoints.db`), so a case started from the command line appears
on the screen. It loads that file strictly: only the data types from
`state.py` are accepted, so nothing else saved in the file can be turned back
into a Python object.

`docs/reviewer_checklist.md` is the written checklist the team member acting
as the reviewer follows in testing and the demo.

### Rubric rows this supports

- 2, agentic thinking: human oversight at both checkpoints.
- 3, working prototype and technical execution: a usable screen, failures
  shown instead of crashing, decisions saved.
- 5, safety: every report and every early stop is seen by a person, and the
  checklist covers legal-opinion wording and unsupported statements.
- 7, demo: the screen is what we show live.

### Files

- `patentscout/review/desk.py`: queue, case view, decision, new case.
- `patentscout/review/app.py`: the Streamlit screen.
- `docs/reviewer_checklist.md`: the reviewer's checklist.
- `tests/test_review_desk.py`: 21 offline tests.

### End-to-end check and integration findings

- Fixture cases run through the desk end to end with every real agent on a
  fake model: FIXCASE1 pauses with a cited draft report, FIXCASE2 stops early
  as vague. I opened the real screen headlessly (Streamlit's test runner) on
  those saved cases: the queue, all ten case sections, the override-without-
  notes error, the approval, the Finished cases page and the New case form all
  worked with no exception.
- Found and fixed in my files: LangGraph warns that loading our saved cases
  without registering their types will be blocked in a future version. The
  desk now registers the `state.py` models.
- For Kapil: `patentscout/run.py` builds its checkpointer without registering
  the types, so it shows the same warning and would break when LangGraph
  turns strict loading on. Same one-line fix as in the desk.
- Not done here: a run on one real case. It needs the real collection and the
  team API key, which are not available in this session (see below).

### Running one real case (on my laptop)

1. Have `.env` with `ANTHROPIC_API_KEY`, `PATENTSCOUT_MODEL` and `DATA_DIR`
   pointing at the folder with Albarrak's built collection and Kapil's indexes.
2. `python -m patentscout.run testcases/chemistry/<one case>.json`
3. `python -m streamlit run patentscout/review/app.py` and decide the case using the
   checklist.
4. Note anything that went wrong and which agent it came from.

### Known limitations and failure cases

- The screen has no login. Anyone who can open it can decide a case; the
  reviewer types their own name. Fine for a class prototype and demo.
- A new case runs in the page's request, so the page waits for the whole
  pipeline (minutes on the real model). There is no progress per agent.
- The queue reads every saved case each time the page loads. With hundreds of
  cases this gets slow.
- A reviewer cannot edit the report on the screen. An override records what
  is wrong in the notes; the report text itself stays as drafted.

### Five questions the professor could ask

1. **Where exactly is the human in the loop?** Every case stops before the
   review step. The reviewer sees why it stopped and everything the agents
   produced, and the case only completes when a decision is saved.
2. **What happens when an agent crashes?** The graph records the error and
   marks the case `needs_review`. It shows at the top of the queue with the
   error as the reason, and the reviewer decides what to do with it.
3. **Why must an override have notes?** An override says the system got it
   wrong. The notes record what was wrong, which is the evidence we need for
   the iteration log and for trusting the system later.
4. **How is the decision saved and the case resumed?** The decision is written
   into the case's saved checkpoint as a `ReviewDecision`, then the graph
   continues from that checkpoint into the review step, which marks the
   report approved or overridden and the case complete.
5. **Why keep the logic separate from the Streamlit code?** So the important
   behavior is tested without a browser: 21 tests cover the queue, the
   decision rules and the resume, and the screen only calls those functions.

## Stage 3b: Sample reports script (2026-11-23)

`scripts/make_sample_reports.py --run-id <run id>` turns saved evaluation runs
into the three sample novelty reports the proposal lists as a deliverable. It
reads the PatentScout runs saved under `DATA_DIR/eval_runs/<run id>/`, picks
one run per domain from the plain-English phrasing, and writes
`results/sample_reports/<case id>.md` plus a README. Each file has the report
exactly as the review screen shows it, then the evidence behind it (invention
text, features, comparison table with verified quotes, Red Team finding, and
any recorded errors). No model is called; every word comes from the saved run.

The pick is rule-based, so nobody can say we hand-picked the best-looking
output: a finished run with report statements and no early stop, then the
most examiner-cited patents found, then the fewest errors, then the most
statements. `--cases` overrides it, and the README records the reason for
every pick.

Known limitations: evaluation runs are never reviewed by a person, so the
samples are labeled unreviewed drafts; a domain with no usable run is listed
as a problem instead of being filled.

Questions: are the samples cherry-picked (the rule is fixed and written in the
README); do they show the system at its best or typical (the best per domain
by that rule, and the evaluation reports every case); why the plain-English
phrasing (it is the realistic input); why include the evidence (so a reader
can check every statement against its quote); why no model call (the samples
must match what the evaluation measured).

## Stage 3c: Usefulness rating form (2026-11-23)

`docs/usefulness_rating_form.md` tells a rater what to read (the three sample
reports and the evidence under each), the one question to answer ("if this
were your invention, how useful would this report be as a starting point
before talking to a patent attorney?"), what each number from 1 to 5 means,
and how to add a row to `results/usefulness_ratings.csv` (case_id, rater,
rater_type, rating, comments). The evaluation summary already reads that file
and shows the mean overall and per rater type.

`tests/test_usefulness_ratings.py` checks the real file on every pull request:
exact columns, ratings 1 to 5, a known case id, a named rater, a rater type of
team, classmate or professional, and no one rating the same report twice.

Known limitations: team members built the system, so their ratings are not
independent; the form says to lead with classmate and professional ratings.
Three reports and a few raters give small numbers.

Questions: why a separate team rater type (to keep our own ratings apart from
independent ones); why one question (a single clear question gives comparable
numbers); what if nobody outside the team rates (the summary shows only team
ratings and we say so); why check the file in tests (a typo would otherwise
silently drop a rating from the mean); can raters see each other's ratings
first (no, the form says to rate before discussing).

## Stage 3d: Report Writer follow-up (2026-11-23)

Two changes from the v1 results. First, the system prompt now says to output
the JSON object only, starting with { and ending with }. In v1, four reports
were cut off because the model wrote reasoning before the JSON and ran out of
output tokens; #30 raised the limit, and this makes the answers shorter too.

Second, every report now has a section "Features with no match in the
compared patents". It lists each feature that no compared patent covers, even
partly, with a verified claim quote. Code works this out from the comparison
table, not the model. Before, the prompt asked the model to end with those
features, but a statement about something missing has no evidence label to
cite, so the citation checker removed it and the reviewer never saw it. The
prompt now tells the model not to write those statements.

Known limitations: "no match" means no match among the compared patents only;
the section says that it does not show the features are new.

Questions: why in code and not the model (it is an exact set difference, and
the proposal says exact work runs in code); does partial count as matched
(yes, a partial verified match is evidence the reviewer should read); does the
section risk a legal opinion (its text is checked by the same legal-opinion
test as the statements); does the JSON-only line change results (only the
text around the JSON, which was thrown away anyway); what if there are no
features (the section is left out).

## Stage 3a: Demo script (2026-11-23)

`docs/demo_script.md` plans the live demo (rubric 7, 10 points). A real case
takes 3 to 4 minutes on the model, so the demo starts the live run first, then
walks through a saved run of the same input made the night before, with each
agent owner explaining their step, and ends with the reviewer approving on the
screen. It covers how to pick the demo case from the full-run results, the
night-before setup (two saved backup runs, a timed rehearsal, a screen
recording), and what to do when the live run fails, has no internet, or is
still running at the end.

Known limitations: the demo case is provisional until the full run; the
timings come from v1 averages, not from a rehearsal on the demo laptop.

Questions: why not run it fully live (3 to 4 minutes of model calls); is the
saved run cherry-picked (same input, and the evaluation reports every case);
what does a case cost (about 4 cents on Haiku in v1); what if the model makes
up a patent (it can only cite evidence code has already verified); what if
the live run fails (the failure is recorded and shown, and the walkthrough
continues on the saved run).
