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
