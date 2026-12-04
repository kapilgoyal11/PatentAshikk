# Live demo script

Owner: Siddharth. The live demo is worth 10 of the 20 presentation points
(rubric 7). It shows one invention going through the whole system: features,
search, comparison table with verified quotes, Red Team blocker, cited report,
and a reviewer approving it on the review screen. This is the script used for
the presentation, with what to do when something fails.

The demo runs on one laptop (Siddharth's) that has the collection, the index
and the API key in `.env`, and Siddharth presents it. Kapil and Ishaan present
the slides. There is no recorded backup video: the professor said one is not
required, and the saved runs below are the backup.

## Timing

| Part | Time |
|---|---|
| Start the live run, explain the input | 0:30 |
| Walk through the saved case while the live run works | 2:30 |
| Approve, show the finished case, come back to the live run | 1:00 |
| **Total demo slot** | **about 4:00** |

A real case takes about 3 minutes on the model (full run: 2.9 minutes on
average, 1.4 to 4.5), and the first run after starting the screen also loads
the index and the embedding model. That is too long to watch, so the demo
starts the live run first and walks through a saved run of the same input
while it works. Both are real runs of the same system on the same input.

## 1. The demo case

**Demo case: 12059569** (medical: an implant that tells its external charger
when something inside it fails, by signalling through the charging coil).
Search cutoff: **2023-02-20**, the patent's filing date.

Chosen from `results/full/per_case.csv` (system `patentscout`, rewrite
phrasing) because it found 4 of the 5 examiner-cited patents, named a cited
patent as the likeliest blocker, wrote a report with 6 cited statements, had
no errors and took 2.3 minutes. The rewrite is short enough to read out.

Why the cutoff: it is how the evaluation works (only patents filed before the
test patent count). With today's date the system finds the real patent, which
covers every feature, and stops early at checkpoint 1 with no report to show.

## 2. Prepare the night before (about 30 minutes)

On the demo laptop, from the repository root:

1. Pull the latest `main`, activate the virtual environment, check `.env`
   (`ANTHROPIC_API_KEY`, `PATENTSCOUT_MODEL_PRICES`, `DATA_DIR=./data`), and
   check that `data/` holds `collection.parquet` and `index/`.
2. Start the screen:
   `python -m streamlit run patentscout/review/app.py --client.toolbarMode minimal`.
   Use `python -m`: plain `streamlit run` fails with "No module named
   patentscout". The toolbar flag hides Streamlit's Deploy button. Leave this
   Terminal window open; stop it with Control+C (not Command+C).
3. To start from an empty queue, stop the screen and delete
   `data/checkpoints.db`, `data/checkpoints.db-shm` and `data/checkpoints.db-wal`.
   This deletes every saved case, so do it before step 4, never after.
4. **Save two backup runs.** On **New case**, run the demo case twice, as
   `DEMO-BACKUP-1` and `DEMO-BACKUP-2`. Do not decide either one; they stay in
   the review queue. The first run also downloads the embedding model, so do
   this with internet.
5. **Rehearse once**: run it a third time as `DEMO-REHEARSAL`, time it, and do
   the whole walkthrough in section 4 on it, including the approval.
6. Open `DEMO-BACKUP-1` and check every section reads well: features make
   sense, the comparison table has quotes, the Red Team names a blocker, the
   report has cited statements.
7. Put the demo text in a note on the desktop for copy and paste.

Two things that catch people on the New case form:

- **Enter submits the form.** Pressing Enter in the case id or date box runs
  the case at once, usually with an empty description ("The invention
  description is empty"). Move between boxes with the mouse, pick the date
  with the calendar, and click **Run**.
- **Clicking in a tab stops its run.** Streamlit stops a run when anything is
  clicked in the same browser tab. Start the live run in one tab and do
  everything else in a second tab.

## 3. On the day

Before the presentation starts:

- Laptop on power, Do Not Disturb on, connected to the projector, screen
  mirrored.
- Screen already running. Two browser tabs on http://localhost:8501, zoomed to
  about 125%: **Tab 1** on **New case** with the case id `DEMO-LIVE` and the
  text pasted (date not yet set), **Tab 2** on **Review queue**.
- Desktop note with the demo text open.

## 4. The demo, step by step

Siddharth clicks and speaks. The lines are a guide, not a script to read.

| # | On screen | What to say |
|---|---|---|
| 1 | **Tab 1, New case.** Pick 2023/02/20 in the calendar, click **Run**. | "An inventor describes an idea in plain English: an implant that tells its charger when something inside has failed. We only let the system search patents filed before this date, so it cannot just find the real patent. A run takes about three minutes, so let's look at a run of the same input from last night." |
| 2 | **Tab 2, Review queue.** Pick `DEMO-BACKUP-1` in **Case**. Close **Draft report** for now. | "Every case stops here, in front of a person. Nothing is final until a reviewer approves it." |
| 3 | Open **Features**. | "The Feature Parser breaks the idea into numbered features, each with search terms, keeping exact terms and numbers as written." |
| 4 | Open **Top candidates**. | "Search uses keyword and meaning-based search over 128,999 U.S. battery patents, once with the whole idea and once per feature. The date filter is applied in code. These are the top 20." |
| 5 | Open **Comparison table**, point at one quote. | "For each patent: which features its claims cover, fully, partly or not at all, with the exact claim text. Code checks every quote word for word against the patent; a quote that fails is sent back once, then dropped." |
| 6 | Open **Red Team finding**. | "One agent argues against the idea: the single patent most likely to block it, and why, and whether it covers every feature." |
| 7 | Open **Draft report**, point at one citation. | "Every statement cites a checked quote. The model only picks which evidence to cite; code attaches the patent and the quote. Code also lists any feature no patent matched. No legal opinion, and every report ends with the same limitations." |
| 8 | Scroll to **Decision**: name, **approve**, a short note, **Save decision**. | "The reviewer approves. Who decided, when and why are saved, and the report is marked approved." |
| 9 | Sidebar, **Finished cases**, pick `DEMO-BACKUP-1`, open **Reviewer decision**. | "And here it is, finished, with the decision on record." |
| 10 | Sidebar, **Review queue**. If `DEMO-LIVE` is there, open it. | "And this is the live run from a few minutes ago, waiting for a reviewer." If it is not there yet: "The live run is still going in the other tab; we'll show it in questions." |

Closing line: "Plain-English idea in; the closest patents, the exact sentences
that overlap, the likeliest blocker and a cited report out; and a person signs
off on every report."

## 5. If something fails

| Problem | Do this |
|---|---|
| The live run shows a red error, or ends as "Needs attention" | Say so plainly ("the model call failed; the system records that instead of crashing and sends the case to the reviewer"), show it in the queue, then carry on with `DEMO-BACKUP-1`. A visible, handled failure is itself evidence for rubric 3. |
| The error says the API usage limit was reached | Same as above. Every new run will fail until the workspace owner raises the limit; the saved runs still open and can be approved. |
| The live run is still going at the end | Approve `DEMO-BACKUP-1` and say the live run will be in the queue for questions. |
| No internet in the room | Skip step 1 and say the live run needs the model API. The saved runs do not need the internet. |
| `DEMO-BACKUP-1` was approved by mistake | Use `DEMO-BACKUP-2`. |
| The screen will not start | Check that the Terminal prompt shows `(.venv)` and that you are in the repository folder, then run the start command again. |

## 6. Likely questions during the demo

- **Why not run it live from start to finish?** It takes about three minutes
  of real model calls; we start it live and show a saved run of the same input
  so the time goes to explaining, not waiting.
- **Is the saved run cherry-picked?** It is a run of the same input made the
  night before, and the evaluation reports every case, including the weak
  ones.
- **What does it cost?** About 3 to 4 cents per case on claude-haiku-5-5 (full
  run, `results/full/summary.md`).
- **What if the model makes up a patent?** It cannot cite one: code builds the
  list of citable evidence from quotes it has already verified.
- **Who approves in real use?** Someone who knows patents, such as a patent
  agent or attorney, before the inventor relies on the report. They approve,
  or override with a written reason.
