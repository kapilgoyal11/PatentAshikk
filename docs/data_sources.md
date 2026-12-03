# Data sources

Owner: Albarrak. This page says exactly which files PatentAshikk is built
from, where they came from, when they were downloaded, and how to rebuild
everything from scratch. It feeds the "Data sources and reproducibility"
section of the report.

## Where the data comes from

PatentAshikk uses the **PatentsView** bulk downloads, which the U.S. Patent
and Trademark Office now hosts on the **USPTO Open Data Portal**
(<https://data.uspto.gov/bulkdata>). We use the bulk files, not the
PatentsView API (paused at the time of the proposal).

Since June 18, 2026 the portal needs a free **USPTO.gov account with
multi-factor authentication**, and since August 18, 2026 four extra profile
fields (job title, organization type, organization name, intended use).
Download links are signed and expire about a minute after they are issued,
so the files are downloaded by clicking them on the portal while signed in.
The old `s3.amazonaws.com/data.patentsview.org` links return 403.

| Dataset on the portal | Product id | Release used | Covers grants |
|---|---|---|---|
| PatentsView Granted Patent Disambiguated Data | `PVGPATDIS` | 2026-04-10 (directory updated 2026-10-06) | 1976-01-01 to 2025-12-31 |
| PatentsView Granted Patent Long Text Data | `PVGPATTXT` | 2026-04-10 for `g_claims_2025`; 2026-03-12 for `g_claims_2001` to `g_claims_2024` | 1976-01-01 to 2025-12-31 |

Downloaded by Albarrak on **2026-11-19**. File sizes and SHA-256 checksums
of every file actually used are recorded in `manifest.json` next to the
built collection (see below).

## Files used

All files are tab-separated, zipped (`.tsv.zip`, one `.tsv` inside), with a
header row, text fields in double quotes and numbers unquoted. Column names
below were read from the files with `scripts/inspect_bulk_files.py`, not
assumed.

| File | Size (zipped) | Rows | Columns the build reads | Used for |
|---|---|---|---|---|
| `g_patent.tsv.zip` | 232 MB | 9,454,161 | `patent_id`, `patent_type`, `patent_date`, `patent_title`, `withdrawn` | title, grant date, utility only, not withdrawn |
| `g_patent_abstract.tsv.zip` | 1.71 GB | 9,454,161 | `patent_id`, `patent_abstract` | abstract (D2) |
| `g_application.tsv.zip` | 72 MB | 9,451,902 | `patent_id`, `filing_date` | filing date (the test cutoff) |
| `g_cpc_current.tsv.zip` | 503 MB | 59,805,669 | `patent_id`, `cpc_group` | collection scope (D1) and domain (D5) |
| `g_us_patent_citation.tsv.zip` | 2.25 GB | 152,631,929 | `patent_id`, `citation_patent_id`, `citation_category` | examiner citations, the answer key (D3) |
| `g_us_application_citation.tsv.zip` | 1.63 GB | 78,562,544 | `patent_id`, `citation_category` | excluded by D3, counted |
| `g_foreign_citation.tsv.zip` | 741 MB | 45,732,784 | `patent_id`, `citation_category` | excluded by D3, counted |
| `g_other_reference.tsv.zip` | 4.38 GB | 65,161,274 | `patent_id` | papers etc., excluded by D3, counted |
| `g_claims_2001.tsv.zip` ... `g_claims_2025.tsv.zip` (25 files) | 6.90 GB total | 107,254,007 | `patent_id`, `claim_sequence`, `claim_number`, `claim_text` | claims (D2) |
| `data_dictionary_PVGPATDIS.xlsx`, `data_dictionary_PVGPATTXT.xlsx` | < 1 MB | | | official column definitions |

Total download: about 18.4 GB zipped. The build reads the files without
unzipping them.

## What we found in the files (Step A)

- **Examiner citations are marked for recent grants.** In
  `g_us_patent_citation`, the `citation_category` column says
  `cited by examiner` for 17.6% to 23.7% of citations made by patents
  granted 2023 to 2025, so the proposal's fallback (parsing the reference
  list in each patent's full text) is not needed.
- **Grants from 2001 have no category** (100% blank), and 4.7% of 2002
  citations are blank. Before 2013 the non-examiner citations are labelled
  `cited by other`; from 2013 they are `cited by applicant`. Our test
  patents are all granted 2023 or later, so their answer keys are complete.
  Older patents only appear as cited prior art, where the category does not
  matter.
- `g_other_reference` (papers and other non-patent references) has **no
  category column**, so those references are counted in total, not split by
  examiner and applicant.
- Every claim's text starts with its own number (for example `1. A ...`),
  and about 38% of claims contain line breaks. The build keeps the number,
  joins all whitespace into single spaces, and stores the claim number
  separately.
- Some values are wrong in the source, for example filing dates in the year
  1074. The build drops and counts them (see "Bad rows" below).
- `g_claims_2001` has 6,175 lines with the wrong number of fields (every
  other file has none). Comparing the claims kept with `num_claims` in
  `g_patent`, 128,982 of 128,999 collection patents (99.99%) have exactly
  their official number of claims; 17 patents granted 2001 to 2006 are each
  missing one claim.

Full citation category shares by grant year:
`python scripts/inspect_bulk_files.py citations ...` (command below) prints
the table; the build host keeps a copy in `DATA_DIR/stepA/`.

## What the build keeps (D1 to D5)

- **Scope (D1):** U.S. utility patents, not withdrawn, granted from
  2001-01-01 through the latest release (2025-12-31), with any current CPC
  code in H01M, H02J 7, G01R 31/36 to 31/396, B60L 58 or A61N 1/378. CPC
  codes appear as `H01M10/44`; a subgroup is compared as a decimal, so
  `G01R31/3865` is inside 31/36 to 31/396 and `A61N1/3787` is inside
  A61N 1/378.
- **Text (D2):** title, abstract and claims. No description text.
- **Answer key (D3):** citations in `g_us_patent_citation` with category
  `cited by examiner`. Citations to applications, foreign patents and
  papers, and non-examiner citations, are excluded and counted in the
  manifest.
- **Candidates (D4, D5):** patents granted 2023-01-01 or later, with claims,
  and with at least 3 examiner-cited patents inside the collection. Domain
  from the CPC codes: chemistry H01M; electronics H02J 7, G01R 31/36 to
  31/396, B60L 58; medical A61N 1/378. A patent in two domains appears in
  both lists. Newest grant first, at most 200 per domain.

## Outputs

Written to `DATA_DIR` (default `./data`, outside git):

| File | Contents |
|---|---|
| `collection.parquet` | One row per patent, the `PatentRecord` fields: `patent_id`, `title`, `abstract`, `claims` (list of `number`, `text`), `filing_date`, `grant_date`, `cpc_codes` (all current codes). Read it back with `patentscout.tools.retrieval.load_collection`. |
| `examiner_citations.parquet` | `citing_patent_id`, `cited_patent_id`, `category` (always `cited by examiner`), `cited_in_collection`. One row per citing/cited pair, for every citing patent in the collection. |
| `manifest.json` | Scope, every source file with size, SHA-256 and download date, rows read and malformed rows per file, rows excluded by reason, collection and citation counts, candidate counts, and checksums of every output. |

Written to the repository (small, allowed in git by CLAUDE.md section 9):
`testcases/candidates/chemistry.csv`, `electronics.csv`, `medical.csv`.
Columns: `patent_id`, `domain`, `owner`, `title`, `abstract`,
`filing_date`, `grant_date`, `examiner_cited_in_collection_count`,
`examiner_cited_ids_in_collection` (semicolon-separated),
`examiner_cited_outside_count`,
`examiner_cited_in_collection_filed_on_or_after_filing_date`,
`other_domains`. **No claim text**, so a teammate can choose patents and
write rewrites from the abstract only.

## Bad rows

Nothing in the source stops the build. A row with the wrong number of
fields is skipped and counted per file (`malformed_rows_skipped`). A row or
patent with an unusable value is dropped and counted under a reason
(`excluded`): not a utility patent, withdrawn, unreadable grant date,
granted before 2001, missing title, missing or unreadable filing date
(including dates before 1790-07-31, the first U.S. patent), filing date
after grant date, empty claim text, repeated claim number, repeated
examiner citation pair. Patents with no abstract or no claims on file are
kept and counted; they are never offered as test candidates.

## Rebuild from scratch

```bash
# 1. Set up (see README.md), then list the files the build needs
python scripts/build_collection.py --list-files

# 2. Sign in at https://data.uspto.gov and download every listed file, unchanged
#    (still zipped), into DATA_DIR/raw  (default ./data/raw)

# 3. Optional: inspect the files (Step A)
python scripts/inspect_bulk_files.py tables
python scripts/inspect_bulk_files.py citations \
    --citation-file g_us_patent_citation.tsv.zip --citing-col patent_id \
    --category-col citation_category --patent-file g_patent.tsv.zip \
    --patent-id-col patent_id --grant-date-col patent_date

# 4. Build the collection, citations, manifest and candidate lists
python scripts/build_collection.py
```

The build took 16 minutes on Albarrak's laptop (8 cores, 16 GB RAM), with
a peak memory footprint of 6.2 GB. The built files total about 250 MB
(`collection.parquet` 248 MB, `examiner_citations.parquet` 2.4 MB).
Two builds from the same files produce identical outputs. The built files
are shared with the team through the shared drive folder (D14), not git.
