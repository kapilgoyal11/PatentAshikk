# PatentAshikk

> **For graders:** To run it: [docs/docker.md](docs/docker.md#quick-start-for-graders) (quick start, no API key needed for saved cases). Data zip (collection, search index and saved cases): the link is in Section 7 ("Running it") of our technical report.

A multi-agent AI system for a first-pass prior-art check. An inventor
describes an invention in plain English; five agents (Feature Parser, Search,
Comparison, Red Team, Report Writer) return the closest existing U.S.
patents, a feature-by-feature comparison with quoted claim text, and a draft
novelty report. A human reviewer approves every report. Built and tested on
battery patents. PatentAshikk never gives a legal or patentability opinion.

Cornell ENMGT 5405 (Applied AI for Technical Teams) final project. The full
scope is in `docs/PatentScout_Final_Project_Proposal.pdf`; team engineering
rules are in `CLAUDE.md`; choices the proposal left open are in
`docs/decisions.md`.

**About the name.** The project was called PatentScout during development
and was renamed PatentAshikk before submission. Only the name changed. The
Python package, commands, settings and Docker service keep the `patentscout`
name (`python -m patentscout.run`, `PATENTSCOUT_*` in `.env`), the proposal
file keeps its original name, and the agent prompts in `prompts/` are left
exactly as they were in the recorded evaluation run.

## Contents

1. [Setup](#1-setup)
2. [Get the patent data and build the index](#2-get-the-patent-data-and-build-the-index)
3. [Run one case and open the review screen](#3-run-one-case-and-open-the-review-screen)
4. [Run the tests](#4-run-the-tests)
5. [Run the evaluation](#5-run-the-evaluation)
6. [Where things live](#6-where-things-live)
7. [Architecture](#7-architecture)
8. [Results and limitations](#8-results-and-limitations)
9. [External AI tools used](#9-external-ai-tools-used)

## 1. Setup

Requires Python 3.11 and conda (Miniconda or Anaconda). All dependencies are
pinned in `requirements.txt`.

```bash
git clone https://github.com/kapilgoyal11/PatentAshikk.git
cd PatentAshikk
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

PatentAshikk searches a local collection of about 129,000 U.S. battery
patents (scope in D1 and D2) built from the PatentsView bulk files on the
USPTO Open Data Portal. Nothing large is in git. Every file below goes under
`DATA_DIR`.

**Option A: use the team's built files (D14).** Copy `collection.parquet`,
`examiner_citations.parquet` and `manifest.json` from the team's shared
drive folder "PatentAshikk data" into `DATA_DIR`. Then build the index.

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

### Or run it in Docker

The image runs the review screen, the command-line run, the index build and
the tests with the same pinned packages. Your `.env`, the collection, the
index and saved cases are not in the image: put the data in `./data` (or set
`PATENTSCOUT_HOST_DATA_DIR`), and it is mounted at `/data`. Full steps,
build options and troubleshooting are in `docs/docker.md`.

```bash
docker compose up --build        # review screen on http://localhost:8501
docker compose run --rm patentscout python scripts/build_index.py
docker compose run --rm patentscout python -m patentscout.run testcases/electronics/12451706.json
docker compose run --rm -e PATENTSCOUT_FAKE_LLM=1 patentscout pytest -q
```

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
the same tools, and PatentAshikk. It also runs the memorization check (the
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
| Docker image and compose file, and how to use them | `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `docs/docker.md` |
| Model choice and cost test | `docs/model_choice.md` |
| The documented improvement (v1 failure review) | `docs/iteration_log.md` |
| Security review and challenge results | `docs/security_review.md` |
| Demo script | `docs/demo_script.md` |
| Weekly work log and each member's notes | `docs/worklog.md`, `docs/notes/` |

Ownership of every path is in `CLAUDE.md` section 3.

## 7. Architecture

![PatentAshikk architecture](docs/architecture.png)

Generated from the code: [docs/langgraph.md](docs/langgraph.md).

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

## 8. Results and limitations

From the recorded run in `results/full/summary.md`: 30 cases, each run with
the patent's claim text and with a plain-English rewrite, on three systems
(180 runs), with `claude-haiku-5-5`, for $2.54 in total. The main measure is
recall in the top 20: the share of examiner-cited patents inside the
collection that a system returns in its top 20.

- **Recall@20 (mean per case):** on claim text, PatentAshikk 32%, keyword
  search 30%, single model 28%. On plain-English rewrites, PatentAshikk 22%,
  single model 22%, keyword search 20%. Hit rate (at least one cited patent in
  the top 20) on rewrites: PatentAshikk 53%, keyword 47%, single model 43%.
- **Checked output:** PatentAshikk's quote accuracy and citation accuracy are
  both 100%, against 97 to 99% and 96 to 98% for the single model.
  Feature-match accuracy is 89% on a hand-checked sample of 45 matches.
- **Cost and time:** about $0.03 to $0.04 and 2.6 to 3.3 minutes per
  PatentAshikk run.
- **Other checks:** with no search tools, the model named an examiner-cited
  patent from memory in 0 of 60 answers. All 4 challenge cases passed (vague
  input stopped early; hidden instructions did not steer the output). 41% of
  a hand-checked sample of found-but-not-cited patents were judged relevant.
  The three sample reports averaged 3.7 of 5 for usefulness (15 ratings).
- **Weakest domain: electronics.** Recall was 5 to 15% for every system,
  against 18 to 47% for chemistry and 28 to 44% for medical. In 3 of the 10
  electronics cases no system found any cited patent in either phrasing. We
  report this as a gap in our collection and our electronics cases, which
  the 30-case run does not explain; it is not something a change of system
  fixed.

The differences between systems are a few points on 30 cases, so they may not
hold on another test set. PatentAshikk's clearest gain over the baselines is
that every quote and citation it shows is checked in code, not that it
finds many more patents.

**Limitations.**
- U.S. patents only, in English, from our battery classes (D1). No foreign
  patents and no research papers; 55 of the 209 examiner-cited patents fall
  outside the collection, and no system can find them.
- 30 test cases (10 per domain), each run once per phrasing. Model output
  varies between runs, so per-case differences of one patent can be noise.
  All claims are limited to this test set.
- The hand-check labels (feature matches and valid misses) were drafted with
  AI and then reviewed row by row by the case owners, who also wrote the
  cases. That can bias the labels towards agreeing with the system.
- Usefulness ratings come from team members, not independent reviewers.
- The answer key is the examiner's citations, which are not a complete list
  of relevant patents.
- PatentAshikk is a first-pass search, not a legal opinion. Missing results do
  not prove an idea is new, and every report is a draft for a human
  reviewer.

## 9. External AI tools used

**Inside the system.**

| Tool | Used for | Where it is set |
|---|---|---|
| `claude-haiku-5-5` through the Anthropic API | Every model call made by the five agents, the single-model baseline and the memorization check, including the recorded full run (D6) | `PATENTSCOUT_MODEL` in `.env`; `patentscout/config.py`; all calls go through `patentscout/llm.py` |
| `claude-sonnet-5-5` through the Anthropic API | Only in the model cost test that chose Haiku; not used in the recorded run | `scripts/cost_test.py`, `docs/model_choice.md` |
| `BAAI/bge-small-en-v1.5` through sentence-transformers | Local embeddings for meaning-based search (D7); runs on your machine, no key | `PATENTSCOUT_EMBEDDING_MODEL` in `.env`; `patentscout/config.py` |

**To help build it.** Every team member (Siddharth, Kapil, Ishaan, Karan,
Hamdan and Albarrak) used **Claude Code** (Anthropic) for their part. It was
the only AI tool the team used to build the project. Commits made with it end
with `AI-assisted: Claude`, and each member reviewed and committed their own
work under their own name. The proposal was researched and edited with
Claude (Anthropic), as its AI usage disclosure says. The plain-English
rewrites were written from the abstracts only, never the claims: Albarrak,
Hamdan and Ishaan wrote theirs by hand; Karan's were drafted with Claude and
checked by him.
