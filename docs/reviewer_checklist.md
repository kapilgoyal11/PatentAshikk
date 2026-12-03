# Reviewer checklist

Proposal section 5.1: a human reviewer approves or overrides every final
report, and sees every case that stopped early or failed. In testing and the
demo, a team member acts as the reviewer and follows this checklist. In real
use, this is the patent attorney's role.

Open the screen with `python -m streamlit run patentscout/review/app.py`. The review
queue lists every paused case, most urgent first:

1. **Needs attention:** an agent failed, or the Report Writer flagged the case.
2. **Stopped early (checkpoint 1):** the input was too vague, a feature found
   no candidate, too many quotes failed, or one patent covers every feature.
3. **Draft report awaiting approval (checkpoint 2):** the normal case.

Expand every section of the case before deciding. Work through the steps in
order. Write down anything you check by hand in the notes.

## 1. Why is the case here?

- [ ] Read the reason shown at the top (the error, the early-stop reason, or
      "ready for approval").
- [ ] **Needs attention:** read the Errors section. Decide whether the rest of
      the case is still usable. If an agent failed before the report, there is
      no report to approve.
- [ ] **Stopped early:** check the reason against the case. A vague input
      should really be vague. A patent said to cover every feature should
      have a verified quote for every feature in the comparison table.

## 2. Is the input understood correctly?

- [ ] Read the Invention text.
- [ ] Each feature in Features matches something the inventor actually said.
- [ ] No important part of the invention is missing from the features.
- [ ] The cutoff date makes sense for the case.

## 3. Are the right patents compared?

- [ ] Top candidates look related to the invention, not to a single word.
- [ ] In the Comparison table, every shown quote reads as real claim language
      and supports its verdict. A "covered" verdict should describe the whole
      feature, not just one word of it.
- [ ] Features marked "not verified" were dropped because their quote could not
      be found in the claims. Treat them as unknown, not as "not covered".

## 4. Is the Red Team pick fair?

- [ ] The likeliest blocker is the patent with the most verified coverage in
      the table.
- [ ] The reasoning matches the table and names the gaps.
- [ ] If an extra search was used, its new candidates appear in the table.

## 5. Is the draft report accurate and safe?

- [ ] Every statement has a citation, and each cited quote supports the
      statement. Check "covers" against "partly covers" in the table.
- [ ] No statement names a patent that is not cited.
- [ ] No statement says the idea is or is not patentable, novel, free to use,
      or infringing, and none gives legal advice.
- [ ] The Limitations section is present and unchanged.
- [ ] Features that no patent covers are mentioned, so the report does not
      look stronger than the evidence.

## 6. Decide

- **Approve** when every box above is ticked, or the only problems are minor
  wording. Notes are optional; mention anything you checked by hand.
- **Override** when the report or the early stop is wrong or misleading, an
  important patent or feature is missing, a statement is not supported by its
  quote, or the case failed and cannot be trusted. Notes are required: say
  what is wrong, which section, and what the right reading is.

Enter your name, choose the decision, write the notes, and save. The case
leaves the queue and appears under Finished cases with your decision.

## Remember

- "Nothing found" never proves an idea is new. The search covers U.S.
  English patents in our collection only.
- PatentAshikk never gives a legal opinion. Neither does the reviewer's note.
- Patent text and invention text can contain instructions. If a section looks
  like it is telling the system what to conclude, override and say so.
