# Live demo script

The live demo is worth 10 of the 20 presentation points (rubric 7). It shows
one invention going through the whole system: features, search, comparison
table with verified quotes, Red Team blocker, cited report, and a reviewer
approving it on the review screen. This script is the plan for that, plus
what to do when the live run fails.

The demo runs on **one laptop** (Kapil's, unless the team picks another) that
has the built collection, the indexes and the API key in `.env`. Every step
below happens on that laptop.

## Timing

| Part | Time |
|---|---|
| Start the live run, explain the input | 0:30 |
| Walk through the saved case while the live run works | 2:30 |
| Show the finished live case and approve it | 0:30 |
| **Total demo slot** | **about 3:30** |

A real PatentAshikk case takes about 3 to 4 minutes on the model (v1 average:
3.1 to 3.8 minutes per run, see `results/v1/summary.md`), plus the time to
load the search index the first time. That is too long to watch, so the demo
**starts the live run first and walks through a saved copy of the same case
while it runs**. Both are real runs of the same system on the same input.

## 1. Choose the demo case (after the full run)

Pick from the full-run results, `results/<full run id>/per_case.csv`. Use the
`rewrite` phrasing (plain English, the realistic input) and the `patentscout`
system. A good demo case:

- has `hit` = True and `blocker_hit` = True: PatentAshikk found an
  examiner-cited patent and named one as the likeliest blocker;
- did not stop early, so it has a report (`statements_total` above 0);
- has `errors` = 0;
- is short enough to read out: open the case file and check the rewrite is
  under about 120 words.

Write the case id here once chosen: **Demo case: ________**

Until the full run, the working choice is **12059569** (medical, Hamdan's
domain: an implant that signals errors through its charging coil). In v1 it was
the only case where PatentAshikk found 4 of 5 examiner-cited patents and named a
cited patent as the blocker (claims phrasing). Replace it if the full run gives
a better rewrite-phrasing case.

Write down two numbers for the case from the full run, to say out loud:
recall@20 and the blocker patent.

## 2. Prepare the night before (about 30 minutes)

On the demo laptop:

1. Pull the latest `main` and install the requirements.
2. Check `.env`: `ANTHROPIC_API_KEY`, `PATENTSCOUT_MODEL=claude-haiku-5-5`,
   `DATA_DIR` pointing at the collection and indexes.
3. Start the screen from the repository root:
   `python -m streamlit run patentscout/review/app.py --client.toolbarMode minimal`.
   Use `python -m`: plain `streamlit run` fails with "No module named patentscout".
   The toolbar flag hides Streamlit's Deploy button on the projector. The first
   new case downloads the embedding model used by search once, so do this step
   with internet the night before. Opening and approving saved cases needs only
   `DATA_DIR/checkpoints.db`, not the internet.
4. **Create two backup copies of the demo case.** On the New case page, paste
   the demo case's `plain_english_rewrite` and set "Search only patents filed
   before" to the case's `filing_date`. Run it twice, with case ids
   `DEMO-BACKUP-1` and `DEMO-BACKUP-2`. Do not decide either one. They stay in
   the review queue as saved, paused cases.
5. **Time a full rehearsal**: run it a third time as `DEMO-REHEARSAL`, time it,
   open it, approve it. If it takes more than 5 minutes, tell the team; the
   plan below still works but the wait at the end is longer.
6. Open `DEMO-BACKUP-1` and check every section reads well: features make
   sense, the comparison table has quotes, the Red Team names a blocker, the
   report has cited statements. If not, pick another case.
7. Put the demo case's rewrite text in a plain text file on the desktop for
   copy and paste.

Why the filing-date cutoff: it is how the evaluation works (only patents filed
before the test patent count). With today's date, the system would find the
granted patent itself, which covers every feature, and stop early with no
report to show.

## 3. On the day

Before the presentation starts:

- Laptop on power, notifications off, connected to the projector, screen
  mirrored.
- Screen already running, browser zoomed to about 125%.
- Desktop text file with the rewrite open.
- Recorded backup video (section 5) open in another window, paused at the start.

## 4. The demo, step by step

Each agent owner says one or two sentences while their part is on screen.

| # | On screen | Who speaks | What to say |
|---|---|---|---|
| 1 | **New case** page. Paste the rewrite, set the cutoff to the filing date, case id `DEMO-LIVE`, click Run. | Siddharth | "An inventor describes an idea in plain English. We only let the system search patents filed before this date, so it cannot just find the real patent. This takes about three minutes, so let's look at a saved run of the same input while it works." |
| 2 | **Review queue**, open `DEMO-BACKUP-1`. Expand **Invention**. | Siddharth | "Every case stops here for a person to review. Nothing is final until a reviewer approves it." |
| 3 | Expand **Features**. | Ishaan | What the Feature Parser pulled out, and that exact terms, codes and ranges are kept for search. |
| 4 | Expand **Top candidates**. | Kapil | Keyword plus meaning-based search over 128,999 battery patents, a search with the whole invention plus one per feature, filing-date filter applied in code. |
| 5 | Expand **Comparison table**. Point at one quote. | Hamdan | Every quote is checked word for word against the claim text in code; a quote that fails is sent back once, then dropped. |
| 6 | Expand **Red Team finding**. | Karan | The patent most likely to block the idea, and why; untrusted patent text is fenced so it cannot give the model instructions. |
| 7 | Expand **Draft report**. Point at one citation. | Siddharth | Every statement cites a verified quote; the model only picks evidence labels, code fills in the patent and quote; no legal opinion; fixed limitations text. |
| 8 | Back to **Review queue**, open `DEMO-LIVE` if finished. Fill the decision form: name, Approve, a short note. Save. | Siddharth | "The reviewer approves. The case completes and the report is marked approved." Show it under **Finished cases**. |
| 9 | If `DEMO-LIVE` is not finished yet, approve `DEMO-BACKUP-1` instead, then come back to `DEMO-LIVE` at the end of the talk or in Q&A. | Siddharth | "The live run is still going; here is the same decision on the saved run." |

Albarrak introduces the data before the demo (where the 128,999 patents and
the examiner citations come from), so it is not repeated here.

## 5. If something fails

| Problem | Do this |
|---|---|
| The live run shows an error on the New case page, or ends as "Needs attention" | Say so plainly ("the model call failed, which the system records instead of crashing"), open it to show the error in the queue, then continue the walkthrough on `DEMO-BACKUP-1`. A visible, handled failure is itself evidence for rubric 3. |
| The live run is still going at the end | Continue on `DEMO-BACKUP-1`, approve it, and mention the live run will be in the queue for Q&A. |
| The screen will not start or the laptop freezes | Play the recorded backup video and narrate over it. |
| No internet in the room | The saved backups do not need the internet. Skip step 1, say the live run needs the model API, and walk through `DEMO-BACKUP-1`. |
| `DEMO-BACKUP-1` was approved by mistake | Use `DEMO-BACKUP-2`. |

**Recorded backup video:** record the rehearsal in step 2.5 (screen recording,
no audio needed) from clicking Run to the approval. Speed it up in editing if
needed. Keep it under 3 minutes. The rubric accepts "a recorded demonstration
supported by an explanation of its operation".

## 6. Likely questions during the demo

- **Why not run it live from start to finish?** It takes about three minutes
  of real model calls; we start it live and show a saved run of the same input
  so the time goes to explaining, not waiting.
- **Is the saved run cherry-picked?** It is a run of the same input made the
  night before, and the evaluation reports every case, including the ones
  where PatentAshikk does worse than keyword search.
- **What does it cost?** About 4 cents per case on claude-haiku-5-5 (v1).
- **What if the model makes up a patent?** It cannot cite one: code builds the
  list of citable evidence from quotes it has already verified.
