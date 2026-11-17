# PatentScout

A multi-agent AI system for a first-pass prior-art check. An inventor
describes an invention in plain English; five agents (Feature Parser, Search,
Comparison, Red Team, Report Writer) return the closest existing U.S.
patents, a feature-by-feature comparison with quoted claim text, and a draft
novelty report. A human reviewer approves every report. Built and tested on
battery patents. PatentScout never gives a legal or patentability opinion.

Cornell ENMGT 4405 (Applied AI for Technical Teams) final project. The full
scope is in `docs/PatentScout_Final_Project_Proposal.pdf`; team engineering
rules are in `CLAUDE.md`; open choices and their status are in
`docs/decisions.md`.

## Setup

Requires Python 3.11.

```bash
git clone https://github.com/kapilgoyal11/PatentScout.git
cd PatentScout
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then fill in values; never commit .env
```

## Run the tests

Tests are fully offline: fake model, synthetic fixtures, no API key.

```bash
pytest
```

## Run one case

The pipeline currently runs end to end on **stub agents** with synthetic
fixture data. Real agents, the patent collection and the indexes arrive in
the team's next stages.

```bash
# Run until the case pauses for the human reviewer
python -m patentscout.run tests/fixtures/cases/FIXCASE1.json

# Re-running reuses the saved case instead of recomputing
python -m patentscout.run tests/fixtures/cases/FIXCASE1.json

# Record the reviewer decision and finish the case
python -m patentscout.run tests/fixtures/cases/FIXCASE1.json --review approve --reviewer "Your Name"
```

Saved cases live in `DATA_DIR` (default `./data`), outside git.

## Repository layout

| Path | What it is |
|---|---|
| `patentscout/` | The system: config, state contracts, llm wrapper, graph, agents, tools |
| `prompts/` | Every model prompt, one file each |
| `scripts/` | Collection build, index build, test case tooling |
| `testcases/` | The 30 test cases, by domain |
| `tests/` | Offline tests and synthetic fixtures |
| `docs/` | Proposal, rubric, decisions, worklog, per-member notes |

Ownership of every path is in `CLAUDE.md` section 3. Setup and
reproducibility instructions get their final pass from Albarrak (D17).
