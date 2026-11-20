# Karan's notes

## Stage 1: Citation checker (2026-11-17)

### What I built and why, in plain English

The Report Writer drafts a novelty report out of short statements, and each
statement points to a patent and a quote from it. The citation checker is the
quality-control step at the end of that line. It never writes anything and it
never asks the AI model anything. It only checks facts, the way an inspector
checks a sample against the batch record: either the record backs the claim
or it does not.

For each statement in a report it runs three checks:

1. **Does the statement have a citation at all?** A statement with none fails.
2. **Is every cited patent number real?** The number must exist in our
   collection. This stops the AI from inventing a patent (CLAUDE.md rule 6.4).
3. **Is every cited quote really in that patent?** The checker hands the quote
   to Hamdan's quote checker, which looks for it word for word in that
   patent's claims (rule 6.3). I call his function rather than copying its
   logic, so there is one definition of "a real quote" in the whole project.

A statement passes only if all three hold for every citation it carries. The
checker gives back one result per statement, with the reasons in plain words
(for example "patent US9999999 is not in the collection"), so the Report
Writer can send the statement back once and then drop it.

It also gives back one number, the **citation accuracy**: the share of
statements that trace back to a quoted patent passage. This is one of the
measures in the proposal (section 5.2). The number comes from code, not from
the model, so it can be trusted in the results table.

The old `check_citation` function from the foundation is unchanged. It still
takes one citation and returns true or false, because Siddharth's Report
Writer calls it. The new functions are built on the same logic.

### Files

- `patentscout/tools/citation_checker.py`: the checks and the accuracy number.
- `tests/test_citation_checker.py`: 10 offline tests.

### Known limitations and failure cases

- **A statement cited only by patent number passes, but does not count toward
  accuracy.** If a statement points to a real patent but has no quote, it
  passes the three checks (there is no quote to fail) but is not "a quoted
  patent passage", so the accuracy number does not count it. This follows the
  proposal's wording. The Report Writer should include a quote in every
  statement; if it does not, accuracy will be below 100% even when nothing is
  wrong.
- **The claim number is not checked.** If a citation says "claim 3" but the
  quote is really in claim 1, the quote still verifies. The quote is real; the
  label is wrong. Checking it would be a small extension.
- **It checks that a quote exists, not that it supports the statement.** A real
  quote can be attached to a statement it does not support. Only a human
  reviewer can catch that, which is why a reviewer approves every report.
- **It is only as strict as the quote checker.** Right now Hamdan's checker is
  the simple version (whitespace-normalized exact match). When he adds the full
  D12 rules (typographic quotes and dashes, case-sensitive), this checker picks
  that up automatically.
- **An empty report gives no accuracy number** (None, shown as n/a), because
  there are no statements to measure.

### Five questions the professor could ask

1. **Why is the citation checker plain code and not another AI call?**
   Because the question has an exact answer: the quote is in the patent or it
   is not. Code gives the same answer every time and cannot be talked into
   agreeing. Using an AI model to check an AI model would add a second source
   of mistakes. This follows the project rule that anything that must be exact
   runs in code.

2. **What happens when a statement fails?**
   The checker does not fix anything. It reports which statement failed and
   why. The Report Writer sends the statement back once, and if it still
   fails, removes it. So no uncited or fabricated statement reaches the
   reviewer.

3. **How is the citation accuracy number defined, and why that way?**
   It is the number of statements that pass all the checks and carry at least
   one verified quote, divided by the total number of statements. The proposal
   defines the measure as the share of statements that trace back to a quoted
   patent passage, so a statement with no quote does not count even though it
   has not failed a check.

4. **How does this connect to the other parts?**
   It uses Hamdan's quote checker to verify quotes. Siddharth's Report Writer
   calls it on every statement. Kapil's evaluation harness reads the accuracy
   number into the results. Because all of them use the same functions, a
   change to the quote rules in one place changes the result everywhere.

5. **What can this not catch?**
   It cannot tell whether a real quote actually supports the statement, and it
   does not check the claim number. It also cannot tell whether the patent
   collection itself is complete. Those are the reasons for the human review
   step and for saying in every report that missing results do not prove
   novelty.

## Stage 2: Chemistry test cases (2026-11-19)

### What I built and why, in plain English

A test case is a real patent that the system should be able to find evidence
for. Each case has the patent, the patents its examiner cited (the answer key),
and a plain-English description of the invention that stands in for what an
inventor would type. I made two chemistry cases from the first 100 rows of the
chemistry candidate list:

- **12506142**: a way to recover lithium from used lithium-ion batteries by
  dissolving the impure lithium hydroxide in a simple alcohol.
- **12463249**: electrodes for a solid-state battery that are filled with a
  polymer and ceramic electrolyte, so lithium ions move through easily.

I created the case files with `scripts/new_testcase.py`, which prints only the
abstract. The rewrites were drafted with Claude from the abstract alone. Neither
of us opened the patent claims, so the rewrite cannot copy claim wording
(proposal section 5.2). I set `owner` to my name because the candidate list
leaves it blank, and `scripts/validate_testcases.py` accepts both files.

### Known limitations

- The word-overlap check against the claims needs the built collection, so it
  has not run on these two cases yet. It runs in the evaluation stage.
- Two cases are a very small sample. They test that the pipeline works on
  chemistry, not how well it works in general.
- Both rewrites are in one style. Real inventors write in many styles, so a
  case set with one writer is easier than the real world.
- I picked these two by title and abstract, not at random, so they may be
  easier or harder than the average chemistry patent.

### Five likely questions

1. **Why does the writer only see the abstract?**
   If the writer saw the claims, the description could copy their wording, and
   the system would find the patent too easily. The abstract is the public
   summary an inventor could realistically write from.

2. **What is the answer key?**
   The patents the examiner cited when granting the test patent, limited to
   granted U.S. patents that are in our collection (decision D3).

3. **How did you choose the patents?**
   From the first 100 rows of the chemistry candidate list, which Ishaan and I
   split. Every row already has at least three examiner citations in the
   collection (decision D4). I chose two different kinds of idea: a chemical
   process and a battery material.

4. **How do you know the rewrite is fair?**
   A word-overlap check compares it to the claim text and flags it if more than
   40 percent of its distinctive words also appear in the claims. It runs in
   the evaluation stage, once the collection is built.

5. **What would you change with more time?**
   More cases, chosen at random, with rewrites written by more than one person
   in different styles.

