# Albarrak's notes

## Stage 1: Data pipeline (2026-11-19)

### What I built and why, in plain English

PatentScout can only find patents that are in its own local collection, and
it can only be graded against an answer key: the earlier patents a patent
examiner cited. My stage builds both, from public data, in a way anyone can
repeat.

**Where the data comes from.** PatentsView publishes every U.S. patent as
big tab-separated tables. Since 2026 they live on the USPTO Open Data Portal
behind a free USPTO.gov login. I downloaded 33 tables (about 18 GB zipped):
the patent list, abstracts, filing dates, CPC classification codes, four
kinds of citations, and the claims for each year 2001 to 2025.
`docs/data_sources.md` lists every file, its size, and the date.

**Step A: check before building.** The proposal said our whole evaluation
depends on the citation file still marking which citations the examiner
added. Before writing any pipeline code I wrote
`scripts/inspect_bulk_files.py`, which reads each file's real column names
and row counts, and for the citation file counts the share of each category
per grant year. Result: for patents granted 2023 to 2025, about 18 to 24% of
citations are marked `cited by examiner`. The flag exists, so we did not
need the proposal's fallback. The script never assumes a file or column
name; it reads them from the files. It also hides any column that could
contain claim text, because I write rewrites for my own test cases and must
never see the claims.

**Step B: the build.** `scripts/build_collection.py` runs
`patentscout/data_pipeline/build.py`, which works in this order:

1. **Scope (D1).** Read the 60 million CPC rows and keep patents with any
   code in H01M, H02J 7, G01R 31/36 to 31/396, B60L 58 or A61N 1/378. CPC
   codes look like `G01R31/3865`. The tricky part is the range 31/36 to
   31/396: a subgroup is a decimal, so `3865` means .3865, which is between
   .36 and .396. `scope.py` handles this and has a test for every edge.
2. **Filter.** Keep utility patents, not withdrawn, granted from 2001.
3. **Dates.** Attach the filing date. This matters most: every test case
   searches only patents filed before the test patent's filing date. A date
   that cannot be read, is before the first U.S. patent (1790), or is after
   the grant date is dropped and counted. The real data has filing dates in
   the year 1074, which is why this check exists.
4. **Text (D2).** Attach the abstract and the claims, reading only the
   claims files for the grant years we need.
5. **Validate.** Each patent becomes a `PatentRecord` from `state.py`, the
   team's shared contract, so Kapil's search code can trust every row.
6. **Answer key (D3).** Keep citations marked `cited by examiner` to other
   U.S. patents, and note whether the cited patent is in our collection.
   Citations to applications, foreign patents and papers are counted in the
   manifest but not used.
7. **Candidates (D4, D5).** For each domain, list up to 200 patents granted
   2023 or later that have claims and at least 3 examiner-cited patents in
   the collection, newest first. These are what my teammates pick their
   test cases from. The lists include the abstract but **never claim
   text**, so the fairness rule holds.
8. **Manifest.** `manifest.json` records the scope, the SHA-256 checksum
   and size of every input and output, rows read, and every dropped row by
   reason, so a reviewer can check exactly what was built.

**Bad rows never crash the build.** The files are streamed with pyarrow in
64 MB blocks, so even the 10 GB citation file never has to fit in memory.
pyarrow reports any line with the wrong number of fields; I count those per
file instead of crashing or silently losing them. (I started with pandas,
but a test showed pandas loses count of bad lines when it reads in chunks.)

**Tests.** Everything is tested offline on 13 synthetic patents in
`tests/fixtures/raw_bulk/`, written in the same format as the real files
(quoted text, tab separators, same column names). The tests cover the scope
edges, every exclusion reason, a malformed row, the answer key, the
candidate rules, no claim text in candidate files, that Kapil's
`new_testcase.py` accepts my candidate rows, missing input files, and that
two builds give identical output.

### Results of the real build

Built on 2026-11-19 from the 2026-04-10 PatentsView release, in 16 minutes:

| | |
|---|---|
| Patents in the collection | 128,999 (granted 2001-01-02 to 2025-12-30) |
| Claims | 1,966,891 (99.99% of patents have exactly their official claim count) |
| By class | H01M 88,296 · H02J 7 38,596 · B60L 58 13,355 · G01R 31/36-31/396 8,478 · A61N 1/378 3,222 (a patent can be in several) |
| By domain | chemistry 88,296 · electronics 51,930 · medical 3,222 |
| Dropped | 17,692 granted before 2001 · 4 withdrawn · 2,394 duplicate claim rows · 352 duplicate citation pairs |
| Examiner citations kept | 274,740 (96,961 to patents inside the collection, 177,779 outside) |
| Candidates eligible / written | chemistry 881 / 200 · electronics 974 / 200 · medical 30 / 30 |
| Disk | 248 MB collection, 2.4 MB citations; raw downloads 17 GB |

Things my teammates should know when picking test cases:
- **Medical has only 30 eligible patents**, enough for Hamdan's 10 but with
  little choice. Most have exactly 3 examiner-cited patents in the
  collection, the D4 minimum.
- Because the lists keep the newest 200, chemistry and electronics
  candidates are all granted in mid to late 2025.
- 70 of the 430 rows have at least one examiner-cited patent filed on or
  after the test patent's own filing date (column
  `examiner_cited_in_collection_filed_on_or_after_filing_date`). Search can
  never return those, so prefer rows where it is 0.
- In 46 rows the abstract repeats the opening words of a claim, which is
  normal for patents. A rewrite from such an abstract may be flagged later
  by the word-overlap check; if so, reword it.

### Known limitations and failure cases

- **The answer key is incomplete by nature.** Examiners do not cite every
  relevant patent. That is why the proposal hand-checks "misses".
- **Cited patents outside the collection cannot be found.** If an examiner
  cited a patent outside our five CPC classes or before 2001, our search
  cannot return it. The candidate lists report this count per patent
  (`examiner_cited_outside_count`), and recall only counts cited patents
  inside the collection.
- **A cited patent can be filed after the test patent.** This happens with
  continuations that claim an earlier priority date. Search filters on
  filing date, so such a patent can never be returned even though it is in
  the collection and the answer key. The candidate lists flag it
  (`examiner_cited_in_collection_filed_on_or_after_filing_date`) so a domain
  owner can avoid those patents, or the harness can exclude them. I raised
  this in the pull request.
- **Medical edge cases.** D5 also counts an H01M patent "whose claims are
  for an implantable or wearable device" as medical. Code cannot judge that
  without reading claims, and the domain owner must not read claims. So
  `medical.csv` uses A61N 1/378 only; such H01M patents stay in
  `chemistry.csv` for Hamdan to judge from the abstract.
- **Patents in two domains** appear in both candidate lists. Kapil's
  `validate_testcases.py` rejects duplicate case ids, so two people cannot
  both pick the same one.
- **Old citation categories.** 2001 grants have no examiner flag at all, and
  before 2013 the applicant's citations are labelled `cited by other`. This
  does not affect our test patents (all 2023 or later).
- **Papers have no category.** `g_other_reference` has no examiner flag, so
  papers are only counted, which matches D3 anyway.
- **Claim text format.** Each claim text in the source starts with its own
  number ("1. A ..."), which I keep. Line breaks are joined into spaces.
  Quotes are checked with whitespace normalized (D12), so this is safe, but
  a quote that includes "1." is still valid.
- **Download friction.** The portal's links expire after about a minute and
  need a signed-in session, so the download is a manual step. The build
  script never downloads; it lists what it needs and where to get it.

### Five questions the professor could ask

1. **Why trust examiner citations as the answer key?**
   Nobody on the team wrote them, and since 2001 U.S. patents record whether
   the examiner or the applicant added each citation (Alcácer, Gittelman and
   Sampat, 2009). We confirmed in Step A that the flag is still present for
   2023 to 2025 grants. It is incomplete, which is why we also hand-check
   misses.

2. **How do you stop the answer leaking into the search?**
   Every patent keeps its filing date, and search only returns patents filed
   before the test patent's filing date. The pipeline makes that date
   reliable: it drops impossible dates (year 1074, before 1790, after grant)
   and counts them, and it flags cited patents filed after the test patent,
   which the cutoff would hide.

3. **Why these CPC classes, and how did you handle the G01R range?**
   They are the battery classes in decision D1: cells and chemistry (H01M),
   charging (H02J 7), battery testing (G01R 31/36 to 31/396), vehicle
   batteries (B60L 58) and implant power (A61N 1/378). CPC subgroups are
   decimals, so 31/3865 sits between 31/36 and 31/396. Comparing them as
   text or whole numbers would get this wrong; there are tests for each edge.

4. **What happens with bad data?**
   It never crashes. Lines with the wrong number of fields are skipped and
   counted per file; patents with unusable values are dropped and counted by
   reason; patents missing an abstract or claims are kept but never offered
   as test cases. All counts are in `manifest.json`.

5. **Could someone else rebuild exactly what you built?**
   Yes. `docs/data_sources.md` names every file, the release and the
   download date; the manifest stores each file's SHA-256, so they can check
   they have the same bytes; and the build is deterministic (a test builds
   twice and compares the outputs byte for byte).

## Stage 2: Test cases, first batch (2026-11-21)

### Which patents I chose and why

The first batch is 3 electronics cases (decision D13):

| patent_id | Title | Examiner-cited in collection | Cited outside |
|---|---|---|---|
| 12479330 | Flexible vehicle charging | 7 | 1 |
| 12422494 | Method for controlling battery power interface converter with ultra-wideband EIS measurement function | 5 | 1 |
| 12395094 | Multi-ratio switched capacitor converter and method of operation thereof | 5 | 2 |

How I chose them, from `testcases/candidates/electronics.csv`:

1. Every examiner-cited patent in the collection was filed before the test
   patent (the `examiner_cited_in_collection_filed_on_or_after_filing_date`
   column is 0). Search filters on filing date, so it could never return a
   cited patent filed later.
2. The patent is in electronics only (`other_domains` empty), so it cannot
   also become a chemistry case, and no teammate had picked it.
3. 4 to 10 examiner-cited patents in the collection. Recall in the top 20 can
   never be above 20 divided by that count, so a case with many cited patents
   has a lower ceiling. A case with only 3 can score only 0, 33, 67 or 100%.
4. At most 3 cited patents outside the collection, so the answer key is
   close to the examiner's full list.
5. Clearly about battery electronics, and one from each of three areas:
   charging control (12479330), battery measurement and monitoring
   (12422494), and power-conversion hardware (12395094).

My first picks were the top 3 rows by examiner-cited count (12434596,
12512692, 12500435). Kapil pointed out in review that with 61, 57 and 30
cited patents their recall could never pass 33%, 35% and 67%, two of them shared 5
cited patents, and two were also in the chemistry list. I replaced all three.

I wrote each rewrite myself from the abstract only, without reading the
claims.

## Stage 2: Test cases, second batch (2026-11-23)

### Which patents I chose and why

7 more electronics cases, which completes my 10:

| patent_id | Title | Area | Examiner-cited in collection | Cited outside |
|---|---|---|---|---|
| 12441210 | Fleet charging station architecture | Charging control | 5 | 3 |
| 12451706 | Multi-voltage vehicle operation | Charging control | 8 | 1 |
| 12431717 | Bidirectional power management techniques | Charging control | 4 | 0 |
| 12358398 | Electric power device, display device, charging rate calculation method, and memory medium | Monitoring | 5 | 1 |
| 12397662 | Battery monitoring method in a rail vehicle | Monitoring | 4 | 2 |
| 12374925 | NFC charging | Hardware / wireless charging | 10 | 3 |
| 12362589 | Multiple output charging system and controller | Hardware / wireless charging | 8 | 3 |

I used the same five criteria as the first batch, and no teammate had picked
any of these. With the first batch, my 10 cases are 4 charging control, 3
monitoring and 3 hardware, so the electronics results cover the whole domain
rather than one niche.

I first picked 12365264 (voltage measurement for a vehicle on-board power
supply), but its abstract in the PatentsView data stops mid-sentence before
the method steps. I could not describe the idea from the abstract alone
without reading the claims, so I replaced it with 12397662.

I wrote each rewrite myself from the abstract only, without reading the
claims.

## Stage 3: README and reproducibility (2026-11-23)

### What I did and why, in plain English

The README is the first thing a grader or a new teammate reads, and the
rubric gives 10 points to documentation and reproducibility. I rewrote it so
someone with a fresh clone can follow it from top to bottom: create the conda
environment, copy `.env.example` to `.env` and fill in the key, prices, budget
cap and `DATA_DIR`, get the patent data, build the indexes, run one case,
open the review screen, run the tests, and run the evaluation. It also says
where every result, prompt and test case lives, describes the five agents and
two human checkpoints, gives the headline numbers from the full run with
their limitations, and lists every external AI tool we used.

I checked every command against the code on main rather than writing it from
memory: the argument names in `patentscout/run.py`, `patentscout/eval/__main__.py`,
`scripts/build_collection.py` and `scripts/build_index.py`, and the review screen's
own instructions in `patentscout/review/app.py`. The model and embedding names
come from `patentscout/config.py` and `results/full/run_info.json`. The data
steps link to `docs/data_sources.md` instead of repeating it.

### What I could and could not verify

- Verified: `pytest` passes offline; every command's flags match the code;
  `build_collection.py --list-files` prints the expected files.
- Not verified here: the conda steps (no conda on my laptop; I used the repo's
  Python 3.11 virtual environment with the same `requirements.txt`), and
  anything that needs the real data or the API key: building the collection
  and index, a real case run, the review screen with real cases, and an
  evaluation run.
- Docker (added 2026-11-28 after Siddharth's PR #46): the README links
  `docs/docker.md` and copies its commands, checked against the merged
  `Dockerfile` and `docker-compose.yml` (`docker compose config` parses). I did
  not build the image or run the container.
- The old README's example ran a fixture case "offline". That no longer works:
  the fake model is only wired up inside the tests, so from the command line
  the case stops with `needs_review`. The new README says a real case needs
  the key and the index, and points to `pytest` for the offline check.

### Known limitations

- A fresh evaluation run will not reproduce the recorded numbers exactly,
  because the API takes no temperature setting (D6). The recorded run in
  `results/full/` is the reference.
- The recorded run's commit is marked `-dirty` in `run_info.json`, meaning it
  started with uncommitted changes. I flagged this in the pull request.
- Option A (copy the built files from the team drive) depends on the drive
  folder staying shared; Option B (rebuild) needs a USPTO.gov sign-in and an
  18 GB download.

### Five questions the professor could ask

1. **Can someone reproduce your results without your laptop?** Yes, up to
   model randomness. The raw data is public (PatentsView on the USPTO Open
   Data Portal), the rebuild is scripted and deterministic (two builds give
   identical files), the manifest records checksums, and the evaluation
   command and every setting are in the README and `run_info.json`.
2. **Why do fresh runs differ from the recorded numbers?** The model's output
   varies run to run, since the API rejects temperature settings. Everything
   exact (cutoffs, ranking, quote and citation checks, metrics) is in code,
   and `report --run-id full` rebuilds the summary from the saved runs.
3. **Why was electronics the weakest domain?** Every system scored 5 to 15%
   recall there, so it is not one system's fault. We report it as a gap in
   our collection and our electronics cases; with 10 cases we cannot pin down
   the cause, and three cases had no cited patent found by any system.
4. **Which AI tools did you use?** Inside the system, `claude-haiku-5-5`
   through the Anthropic API and the local `BAAI/bge-small-en-v1.5` embedding
   model. The README lists the tools each of us used to build it.
5. **How do you keep keys and data out of git?** Keys only live in each
   person's `.env`, which is git-ignored; the README and `.env.example` hold
   placeholders only. Data, indexes and saved cases live in `DATA_DIR`
   (`./data` is git-ignored), and the built collection is shared through the
   team drive (D14).
