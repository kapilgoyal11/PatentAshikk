# Report usefulness rating form

Owner: Siddharth. Proposal section 5.2: "1–5 rating of three sample reports by
classmates, and by a patent professional if we can arrange one."

The ratings go in `results/usefulness_ratings.csv`. The evaluation summary reads
that file (`patentscout/eval/sheets.py`) and reports the mean rating overall and
for each rater type, so the file format below must be followed exactly.

## What you rate

The three sample reports in `results/sample_reports/` (one per domain). Each
file has the draft report first, then the evidence behind it: the invention as
given to the system, the features, the comparison table with the quoted claim
text, and the Red Team finding.

## How to rate

1. Read the invention description first, as if it were your own idea.
2. Read the draft report. Then look at the evidence below it and check a few
   statements against their quotes.
3. Answer one question: **if this were your invention, how useful would this
   report be to you as a starting point before talking to a patent attorney?**
4. Pick one number. Rate before you talk to anyone else about the report.

| Rating | Meaning |
|---|---|
| 5 | Very useful. I would act on it: I know which patents to read first and what to ask the attorney. |
| 4 | Useful. Mostly right and clear, with small gaps or one weak statement. |
| 3 | Somewhat useful. Some good leads, but I would have to redo a fair part of the search myself. |
| 2 | Barely useful. The patents or statements mostly miss what the invention is about. |
| 1 | Not useful, or misleading. |

Things to judge: do the patents found match the invention; is the likeliest
blocker a sensible pick; is each statement backed by the quote it cites; is the
report clear to someone who is not a patent expert; does it say what it could
not check. Do not rate on writing style alone, and do not mark a report down for
refusing to say whether the idea is patentable: it is designed never to say that.

## How to record it

Add one row per report you rated to `results/usefulness_ratings.csv`:

| Column | What to put |
|---|---|
| `case_id` | The case id from the report file name, for example `12059569`. |
| `rater` | Your name. |
| `rater_type` | `team member` if you are on the PatentAshikk team, `classmate` if you are in the class but not on the team, `professional` for a patent professional. |
| `rating` | A whole number from 1 to 5. |
| `comments` | One or two sentences: the main reason for your rating. Put the text in double quotes if it has a comma. |

Example row:

```
12059569,Jane Doe,classmate,4,"Blocker makes sense; one statement only half matches its quote."
```

One row per report per person. Do not edit anyone else's row. Team members
send their rows in a pull request (the test in
`tests/test_usefulness_ratings.py` checks every row). Raters outside the team
can fill in a copy of this table on paper or in a message, and Siddharth adds
their rows with their name.

## Reading the results

Team members built the system, so their ratings are not independent. For
this submission all ratings are from team members (`team member`);
no classmate or patent professional rated, so the slides and the write-up
must say the ratings are from team members only. The three sample reports
are the best run per domain (the rule in `results/sample_reports/README.md`),
so word the slide as "ratings of the best run per domain, by team members". The summary shows each
rater type separately. With three reports and a few raters the numbers are
small; report them as counts and means, not as proof that the system is
useful.
