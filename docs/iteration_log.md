# Iteration log. Owner: Ishaan.

Proposal 5.2 commits to at least one documented change before the full run,
with before-and-after results per case (rubric row 4, "Iterative improvement").
This log records the failure review of version one, the change made, and its
measured effect, including any case that got worse. Evidence only: every
claim below points to a run id, a case id, or a file in `results/`.

## 1. Version-one run

| Item | Value |
|---|---|
| Run id | [[from results/v1/]] |
| Git commit | [[from the run record]] |
| Cases (D13) | 4 chemistry (12506142, 12463249, 12347881, 12322836), 3 electronics [[ids]], 3 medical [[ids]] |
| Systems | keyword, single_model, patentscout |
| Phrasings | claims, rewrite |
| Source files | `results/v1/summary.md`, `per_case.csv`, `per_domain.csv` |

## 2. Lead from the 2-case pilot (before v1)

Kapil's 2-case pilot (2026-11-23) had plain keyword search ahead of
PatentScout on recall, most sharply for chemistry on the claims text
(keyword 67%, PatentScout 0%). Hypothesis to test, not a result: the Feature
Parser paraphrases precise claim wording, so exact terms that keyword search
depends on (chemical names, numbers, ranges) are lost from the search terms.

### Check on case 12463249, claims text (2026-11-23)

`scripts/try_feature_parser.py --case testcases/chemistry/12463249.json
--phrasing claims`, real model (`claude-haiku-5-5`), run twice. The term check
counts an input term as kept if it appears inside any feature's search terms.

| Exact input terms | Run 1 | Run 2 |
|---|---|---|
| Formulas and product codes (e.g. `LiPF6`, `LiClO4`, `NCM811`, `LiNi0.8Co0.1Mn0.1O2`, the doped LLZO formula) | 0 of 11 | 0 of 11 |
| Long technical words (e.g. `glutaronitrile`, `diacrylate`, `plasticizer`) | 6 of 16 | 8 of 16 |
| Numbers and ranges (e.g. `60`–`96` wt%, `10-2000` nm) | few; the meaningful ranges were lost | same |

What the evidence shows:
- **Every chemical formula and product code was lost from the search terms in
  both runs.** The feature *text* sometimes names them (run 1's F3 listed
  LiFePO4, NCM811, NCM523, NCM622), but the search terms replace them with
  generic phrases such as "NCM cathode active material" and "lithium salt
  electrolyte additive". These exact strings are the terms a keyword search
  over claims matches on.
- **Numeric ranges were lost.** The 60–96 wt% loading became "electrode
  active material loading wt%", and the 10–2000 nm size became "nanoparticle
  diameter nm".
- **The model adds words that are not in the input**: 37 in run 2, e.g.
  "carbon black", "nanotube", "graded", "garnet-type". Some are useful
  synonyms (garnet for LLZO); others name materials the claims don't mention.
- **Output varies between runs.** The same input gave different feature
  splits and terms, so a single run per case is noisy.

The same case's plain-English rewrite gave 5 features with no formulas in the
input to lose, which fits the pilot: the gap is sharpest on the claims text.

Reading: this supports the hypothesis for one chemistry case on the claims
text. It is one case, so the v1 failure review below decides whether it is
the main cause.

### Candidate change, tried on the same case (2026-11-23)

Prompt: search terms must include every exact identifier (formulas,
compound names, codes, values with units or ranges) copied character for
character, and must not add materials the input doesn't mention. Code: an
identifier from the input that a feature's text names but its terms dropped
is added back as a term (tests in `tests/test_feature_parser.py`).

| 12463249, claims text | Before (2 runs) | After (4 runs that produced features) |
|---|---|---|
| Formulas and codes kept | 0 of 11, 0 of 11 | 11 of 11 in every run |
| Numbers and ranges kept | few; 60–96 wt% and 10–2000 nm lost | 20 of 28 in the run measured |
| Search-term words not in the input | 37 | 16 |

**Side effect found:** the longer answer hits the 2048-token output limit on
the first attempt in every run after the change. The retry for invalid
output then usually succeeds (cost about doubles), but in 1 of 5 runs both
attempts were cut off, so no features were produced and the case would go to
the reviewer. Fix needed outside my files: a Feature Parser output limit in
`config.py` (Kapil), like `single_model_max_output_tokens`.

## 3. Failure review

A failure is any run where PatentScout missed an examiner-cited patent in the
collection, or a quote or citation failed. Each one is traced to one stage:

- **features**: a cited patent's key idea has no feature, or a feature merges or splits ideas badly;
- **search terms**: the feature is right but its terms lack the exact wording the cited patent uses;
- **search / fusion**: the right terms ran, but ranking or keyword-vs-meaning fusion (D8) pushed the patent out of the top 20;
- **comparison**: found, but quotes failed or the verdicts were wrong;
- **data**: the cited patent is missing or unusable in the collection, or the rewrite lacks the idea.

### 3.1 Per case

| Case | Domain | Phrasing | Recall: keyword | Recall: single model | Recall: PatentScout | Missed cited patents | Found by keyword but not PatentScout | Stage at fault | Evidence |
|---|---|---|---|---|---|---|---|---|---|
| [[case]] | | claims | | | | | | | |
| [[case]] | | rewrite | | | | | | | |

### 3.2 Counts

| Stage at fault | Runs | Domains | Case ids |
|---|---|---|---|
| features | | | |
| search terms | | | |
| search / fusion | | | |
| comparison | | | |
| data | | | |

### 3.3 Quote and citation failures

[[Per case: quotes offered, quotes failed, citation failures; from summary.md.]]

## 4. The change

**What:** [[one change, in feature_parser.py and/or prompts/feature_parser*.md]]

**Why:** [[the failure counts above that it targets]]

**What it should not affect:** [[e.g. vague-input early stop, injection handling; covered by the existing tests]]

## 5. Before and after (same cases, same settings, only the change differs)

| Case | Domain | Phrasing | Recall before | Recall after | Hit before | Hit after | Change |
|---|---|---|---|---|---|---|---|
| [[case]] | | | | | | | |

Cases that got worse, and why: [[list every one]]

Before run id: [[v1]] · After run id: [[rerun]] · Commit of the change: [[sha]]
