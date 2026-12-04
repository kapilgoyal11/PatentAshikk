# Running PatentAshikk in Docker

Owner: Siddharth. The container runs the review screen, the command-line run,
the index build and the tests, with the same code and pinned packages as a
local install. Files: `Dockerfile`, `docker-compose.yml`, `.dockerignore`.

## Quick start for graders

This runs the review screen on your own machine with the team's data and saved
cases. You need Docker Desktop (Mac or Windows) or Docker Engine (Linux), the
repository, and the team's data zip (`patentashikk_data.zip`, shared with the
course staff by the team; it holds `collection.parquet`, `index/` and
`checkpoints.db`).

```bash
git clone https://github.com/kapilgoyal11/PatentAshikk.git
cd PatentAshikk
cp .env.example .env
mkdir -p data
unzip ~/Downloads/patentashikk_data.zip -d data/
docker compose up --build
```

On Windows (PowerShell), use `Copy-Item .env.example .env`,
`New-Item -ItemType Directory -Force data` and
`Expand-Archive $HOME\Downloads\patentashikk_data.zip -DestinationPath data`
for the three middle lines. Then open http://localhost:8501.

- **Finished cases** shows cases the team ran and approved, with every agent's
  output: features, top patents, comparison table with checked quotes, Red
  Team finding, the cited report and the reviewer's decision.
- **Review queue** shows saved cases still waiting for a decision. You can
  approve or override one there.
- **New case** runs a new invention through all five agents. It needs an
  Anthropic API key: put it in `.env` as `ANTHROPIC_API_KEY=...`, stop the
  screen with Ctrl+C and run `docker compose up` again. A run takes about
  3 minutes. Without a key the run is recorded as failed and lands in the
  review queue as "Needs attention"; nothing crashes.

The first `docker compose up --build` takes several minutes (it downloads
Python packages, CPU-only PyTorch and the search model). Later starts take
seconds. Without the data zip, the screen opens with an empty queue and the
tests still run (see "Other commands" below).

## What is in the image, and what is not

In the image: Python 3.11, the packages in `requirements.txt`, CPU-only
PyTorch, the code, prompts and test cases, and the embedding model used by
search (downloaded at build time, so search works without internet).

Not in the image (CLAUDE.md section 9): your `.env` and API key, the patent
collection, the search index and saved cases. They stay in your data folder on
your own machine, which is mounted into the container at `/data`. Cases you
run or approve in the container are saved there, so they are still there next
time.

## Before you start

1. Install Docker Desktop (Mac or Windows) or Docker Engine (Linux).
2. In the repository folder, copy `.env.example` to `.env` and fill in
   `ANTHROPIC_API_KEY` and `PATENTSCOUT_MODEL_PRICES`. Leave `DATA_DIR` as it
   is: the container always uses `/data`.
3. Put the data in `./data` next to the code:
   - `data/collection.parquet` (from the team Drive), and
   - `data/index/` (from a teammate, or build it with the command below).

   To use a data folder somewhere else, set `PATENTSCOUT_HOST_DATA_DIR` to its
   path before running compose.

## Review screen

```bash
docker compose up --build
```

Open http://localhost:8501. Stop it with Ctrl+C. The first build takes a few
minutes and downloads PyTorch and the other packages; later starts take
seconds.

Without compose:

```bash
docker build -t patentscout .
docker run --rm -p 8501:8501 --env-file .env -e DATA_DIR=/data \
    -v "$(pwd)/data:/data" patentscout
```

## Other commands in the container

```bash
# Build the search index from data/collection.parquet (about 20 to 30 minutes)
docker compose run --rm patentscout python scripts/build_index.py

# Run one case from the command line
docker compose run --rm patentscout python -m patentscout.run tests/fixtures/cases/FIXCASE1.json

# Run the tests (offline, fake model, no API key needed)
docker compose run --rm -e PATENTSCOUT_FAKE_LLM=1 patentscout pytest -q
```

## Build options

| Build argument | Default | Use |
|---|---|---|
| `BASE_IMAGE` | `python:3.11-slim` | Another Python 3.11 base image. |
| `TORCH_INDEX_URL` | PyTorch CPU index | Where CPU-only PyTorch comes from. |
| `TORCH_VERSION` | `2.15.0` | The PyTorch version `sentence-transformers` resolves to today. |
| `PRELOAD_EMBEDDING_MODEL` | `1` | `0` skips the model download at build time; it then downloads on the first new case. |

Example: `docker build --build-arg PRELOAD_EMBEDDING_MODEL=0 -t patentscout .`

## Troubleshooting

- **Port 8501 is already in use:** stop the other review screen, or change the
  left number in `ports` in `docker-compose.yml` (for example `"8502:8501"`)
  and open that port instead.
- **"Permission denied" writing `checkpoints.db` (Linux only):** the container
  runs as user id 1000. Run `sudo chown -R 1000 data` once. Docker Desktop on
  Mac and Windows does not need this.
- **Search fails with a message to run `build_index.py`:** `data/index/` is
  missing or out of date. Build it with the command above.
- **New case fails with an authentication error:** the API key in `.env` is
  missing or wrong. Saved cases still open and can be approved without it.

## Known limitations

- The image is large (a few GB) because of PyTorch and the embedding model.
- The data is not inside the image, so the container is not a one-file
  hand-off: whoever runs it also needs the collection and index.
- Checked on a Mac with Apple Silicon (2026-12-04): the default build
  (`python:3.11-slim`, CPU-only PyTorch, model download) took about 90
  seconds, and with the team's data folder mounted the review screen showed
  the saved cases in Finished cases and Review queue. Also checked on Linux
  x86_64 with an equivalent Python 3.11 base: the image builds and all tests
  pass inside it. Windows was not tried.
