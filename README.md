# PatentScout

A multi-agent AI system for a first-pass prior-art check. An inventor
describes an invention in plain English; five agents (Feature Parser, Search,
Comparison, Red Team, Report Writer) return the closest existing U.S.
patents, a feature-by-feature comparison with quoted claim text, and a draft
novelty report. A human reviewer approves every report. Built and tested on
battery patents. PatentScout never gives a legal or patentability opinion.

Cornell ENMGT 4405 (Applied AI for Technical Teams) final project. The full
scope is in `docs/PatentScout_Final_Project_Proposal.pdf`; team engineering
rules are in `CLAUDE.md`; choices the proposal left open are in
`docs/decisions.md`.

## Contents

1. [Setup](#1-setup)
2. [Get the patent data and build the index](#2-get-the-patent-data-and-build-the-index)
3. [Run one case and open the review screen](#3-run-one-case-and-open-the-review-screen)
4. [Run the tests](#4-run-the-tests)
5. [Run the evaluation](#5-run-the-evaluation)
6. [Where things live](#6-where-things-live)
7. [Architecture](#7-architecture)

## 1. Setup

Requires Python 3.11 and conda (Miniconda or Anaconda). All dependencies are
pinned in `requirements.txt`.

```bash
git clone https://github.com/kapilgoyal11/PatentScout.git
cd PatentScout
conda create -n patentscout python=3.11
conda activate patentscout
pip install -r requirements.txt
```

### Settings: `.env`

Every setting is read from `.env` by `patentscout/config.py`. Start from the
example file, which lists every setting with its default:

```bash
cp .env.example .env
```

Then edit `.env`. Never commit it (it is in `.gitignore`), and never put a
key in the README, code or an issue.

| Setting | What to put there |
|---|---|
| `ANTHROPIC_API_KEY` | Your Anthropic API key. The team shares one capped key privately (D15). Tests do not need it. |
| `PATENTSCOUT_MODEL` | The model name. Default `claude-haiku-5-5` (D6, `docs/model_choice.md`). |
| `PATENTSCOUT_MODEL_PRICES` | Prices per million tokens, used to record cost. The values used for the recorded run are in `results/full/run_info.json`. |
| `PATENTSCOUT_BUDGET_CAP_USD` | Spending cap for one evaluation run (D16). `0` means not set, and the harness refuses a real run. The recorded run used `8`. |
| `DATA_DIR` | Where the collection, indexes, saved cases and evaluation runs live, outside git. Default `./data`, which `.gitignore` already excludes. |

Leave `PATENTSCOUT_FAKE_LLM=0`. The fake model is only for the test suite;
it cannot run a case from the command line.

## 2. Get the patent data and build the index

PatentScout searches a local collection of about 129,000 U.S. battery
patents (scope in D1 and D2) built from the PatentsView bulk files on the
USPTO Open Data Portal. Nothing large is in git. Every file below goes under
`DATA_DIR`.

**Option A: use the team's built files (D14).** Copy `collection.parquet`,
`examiner_citations.parquet` and `manifest.json` from the team's shared
drive folder "PatentScout data" into `DATA_DIR`. Then build the index.

**Option B: rebuild the collection from the raw files.** The raw downloads
are about 18 GB and need a free USPTO.gov sign-in. `docs/data_sources.md`
lists every file, where it comes from, its release date and checksums, and
the full rebuild steps. In short:

```bash
python scripts/build_collection.py --list-files   # which files to download, and from where
# download them, still zipped, into DATA_DIR/raw
python scripts/build_collection.py               # writes the collection to DATA_DIR
```

**Build the search indexes** (BM25 keyword index and FAISS meaning-based
index). The first run downloads the embedding model
`BAAI/bge-small-en-v1.5` (D7), which needs no key.

```bash
python scripts/build_index.py                    # reads DATA_DIR/collection.parquet, writes DATA_DIR/index/
```

## 3. Run one case and open the review screen

Needs the API key, the collection and the index from steps 1 and 2. A case
file is one of the 30 test cases; the system is given its plain-English
rewrite and may only search patents filed before the case's cutoff date.

```bash
# Run until the case pauses for the human reviewer
python -m patentscout.run testcases/electronics/12451706.json

# Running it again reuses the saved case instead of calling the model again
python -m patentscout.run testcases/electronics/12451706.json

# Record the reviewer's decision and finish the case
python -m patentscout.run testcases/electronics/12451706.json --review approve --reviewer "Your Name"
```

Use `--review override` with `--notes "..."` to override instead. Saved cases
live in `DATA_DIR`. If an agent fails or times out, the case is saved with
status `needs_review` and sent to the reviewer; nothing crashes.

**Review screen** (Streamlit). Run it from the repository root with
`python -m`; plain `streamlit run` cannot import `patentscout`.

```bash
python -m streamlit run patentscout/review/app.py
```

It has three pages: the review queue (cases waiting for a reviewer, with the
approve or override form), finished cases, and a new-case form that runs an
invention description end to end. The reviewer checklist is in
`docs/reviewer_checklist.md`.

## 4. Run the tests

The tests run offline: a fake model, small synthetic fixtures in
`tests/fixtures/`, no API key, no network and no real patent data. GitHub
Actions runs them on every pull request.

```bash
pytest
```

The challenge cases (two vague inputs and two hidden-instruction cases) run
on the real model with `python scripts/run_challenge_cases.py`; results are
in `docs/security_review.md`.

## 5. Run the evaluation

Needs the API key, prices and budget cap in `.env`, and the collection and
index in `DATA_DIR`.

```bash
python -m patentscout.eval run --run-id full
python -m patentscout.eval report --run-id full
```

`run` runs every one of the 30 cases twice (claim text and plain-English
rewrite) on all three systems: keyword search alone, a single AI model with
the same tools, and PatentScout. It also runs the memorization check (the
model with no tools) and the rewrite overlap check, then writes
`results/full/`. It stops when the budget cap is reached, and rerunning the
same run id reuses finished runs. It also exports the hand-check sheets to
`DATA_DIR/eval_runs/full/sheets/`.

`report` makes no model calls. It rereads the saved runs, the returned
hand-check sheets and `results/usefulness_ratings.csv`, and rewrites
`results/full/`.

Model output varies between fresh runs (D6: the API takes no temperature
setting), so a new run will not match the recorded numbers exactly. The
recorded run is the reference; `report --run-id full` rebuilds the summary
from it.

## 6. Where things live

| What | Where |
|---|---|
| Evaluation results (headline tables, per domain, per case) | `results/full/summary.md` |
| Per-case and per-domain numbers, overlap and memorization checks | `results/full/*.csv` |
| Model, commit, settings and cost of the recorded run | `results/full/run_info.json` |
| First 10-case run (version one, before the documented change) | `results/v1/` |
| The three sample novelty reports, one per domain | `results/sample_reports/` (index in its `README.md`) |
| Report usefulness ratings | `results/usefulness_ratings.csv` |
| Every prompt, one file each | `prompts/` |
| The 30 test cases (10 per domain) | `testcases/chemistry/`, `testcases/electronics/`, `testcases/medical/` |
| Challenge cases (vague input, prompt injection) | `testcases/challenge/` |
| Candidate patents the cases were chosen from | `testcases/candidates/` |
| Evaluation harness and both baselines | `patentscout/eval/`, `patentscout/baselines/` |
| Data sources, dates and rebuild steps | `docs/data_sources.md` |
| Model choice and cost test | `docs/model_choice.md` |
| The documented improvement (v1 failure review) | `docs/iteration_log.md` |
| Security review and challenge results | `docs/security_review.md` |
| Demo script | `docs/demo_script.md` |
| Weekly work log and each member's notes | `docs/worklog.md`, `docs/notes/` |

Ownership of every path is in `CLAUDE.md` section 3.

## 7. Architecture

```
invention text
  -> Feature Parser -> Search -> Comparison -> Red Team -> Report Writer -> Reviewer -> final report
                                                   |                          ^
                                                   +-- early stop ------------+
```

The agents run in a LangGraph graph (`patentscout/graph.py`) with a SQLite
checkpointer, so every case is saved and can be resumed. They share one
`CaseState` (`patentscout/state.py`, Pydantic models). Every model call goes
through `patentscout/llm.py`, and model output is parsed into a Pydantic
model.

| Agent | Input | Output | Tools |
|---|---|---|---|
| Feature Parser (`agents/feature_parser.py`) | Plain-English description | 3 to 8 numbered features with search terms; flags input that is too vague (D9) | AI model |
| Search (`agents/search.py`) | Features | Top 20 candidate patents | BM25 keyword search plus FAISS meaning-based search, fused by reciprocal rank (D8); filing-date filter; checks every feature is covered and rewrites weak queries, at most 2 retries |
| Comparison (`agents/comparison.py`) | Features and candidates | Table of which features each patent covers, with quoted claim text | AI model; quote checker (`tools/quote_checker.py`) sends unverified quotes back once |
| Red Team (`agents/red_team.py`) | Comparison table | The patent most likely to block the idea, and why | AI model; may request one extra targeted search |
| Report Writer (`agents/report_writer.py`) | Everything above | Draft novelty report with a citation for every statement and the fixed limitations text | AI model; citation checker (`tools/citation_checker.py`) |

**Two human checkpoints.** (1) Early stop (D11): the case goes straight to the
reviewer when one patent has a verified quote for every feature, or when the
evidence is unclear (vague input, a feature with no candidate after all
retries, or more than half the quotes failing). (2) The reviewer approves or
overrides every final report, on the review screen (`patentscout/review/`).

**Exact work runs in code, not the model:** filing-date cutoffs, scoring and
ranking, quote checking, citation checking, checking every patent number
exists in the collection, and every metric. Patent and invention text are
treated as untrusted data (`patentscout/safety.py`).
