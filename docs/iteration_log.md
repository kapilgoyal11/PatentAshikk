# Iteration log. Owner: Ishaan.

Proposal 5.2 commits to at least one documented change before the full run,
with before-and-after results per case (rubric row 4, "Iterative improvement").
This log records the failure review of version one, the change made, and its
measured effect, including any case that got worse. Evidence only: every
claim below points to a run id, a case id, or a file in `results/`.

## 1. Version-one run

| Item | Value |
|---|---|
| Run id | `v1` (PR #31) |
| Git commit | `26b1e9a` |
| Model | `claude-haiku-5-5`; cost $0.97 for 60 runs |
| Cases (D13) | 4 chemistry (12322836, 12347881, 12463249, 12506142), 3 electronics (12395094, 12422494, 12479330), 3 medical (11938327, 12059569, 12143776) |
| Systems | keyword, single_model, patentscout |
| Phrasings | claims, rewrite |
| Source files | `results/v1/summary.md`, `per_case.csv`, `per_domain.csv`, `overlap.csv` |

Headline (pooled Recall@20 over the 58 cited patents inside the collection):

| Phrasing | Keyword | Single model | PatentAshikk |
|---|---|---|---|
| claims | 28% | 22% | 14% |
| rewrite | 21% | 19% | 9% |

PatentAshikk's quotes and citations were 100% verified (single model 95–98%),
and the memorization check found 0 of 20 answers naming a cited patent.

## 2. Lead from the 2-case pilot (before v1)

Kapil's 2-case pilot (2026-11-23) had plain keyword search ahead of
PatentAshikk on recall, most sharply for chemistry on the claims text
(keyword 67%, PatentAshikk 0%). Hypothesis to test, not a result: the Feature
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

A failure is any run where PatentAshikk missed an examiner-cited patent in the
collection, or a quote or citation failed. Each one is traced to one stage:

- **features**: a cited patent's key idea has no feature, or a feature merges or splits ideas badly;
- **search terms**: the feature is right but its terms lack the exact wording the cited patent uses;
- **search / fusion**: the right terms ran, but ranking or keyword-vs-meaning fusion (D8) pushed the patent out of the top 20;
- **comparison**: found, but quotes failed or the verdicts were wrong;
- **data**: the cited patent is missing or unusable in the collection, or the rewrite lacks the idea.

Recall@20 is computed from Search's ranks 1–20, before Comparison runs
(Kapil's v1 notes), so a recall miss is caused by features, search terms,
search, or data, not by Comparison.

### 3.1 Per case: Recall@20 (from `results/v1/summary.md`)

| Case | Domain | Cited in / outside collection | Keyword (claims) | PatentAshikk (claims) | Keyword (rewrite) | PatentAshikk (rewrite) | Formulas and codes in the claims kept in search terms (v1 parser) |
|---|---|---|---|---|---|---|---|
| 12322836 | chemistry | 5 / 0 | 80% | 20% | 80% | **0%** | 0 of 1 |
| 12347881 | chemistry | 12 / 4 | 0% | 0% | 0% | 8% | none in input |
| 12463249 | chemistry | 3 / 0 | 67% | **0%** | 33% | 33% | 0 of 11 |
| 12506142 | chemistry | 3 / 0 | 0% | 0% | 0% | 0% | 1 of 7 |
| 12395094 | electronics | 5 / 2 | 80% | 20% | 20% | 20% | none in input |
| 12422494 | electronics | 5 / 1 | 0% | 0% | 0% | 0% | none in input |
| 12479330 | electronics | 7 / 1 | 14% | 29% | 14% | 14% | 0 of 3 |
| 11938327 | medical | 6 / 0 | 0% | 0% | 17% | 17% | none in input |
| 12059569 | medical | 5 / 0 | 80% | 80% | 80% | **0%** | none in input |
| 12143776 | medical | 7 / 18 | 14% | 0% | 0% | 0% | none in input |

The last column is from `scripts/try_feature_parser.py`'s term check on the
same input with the v1 Feature Parser (one run per case, section 5.2).

### 3.2 What failed, how often, and where

**A. Keyword search found cited patents that PatentAshikk missed: 6 of 20
runs** (claims: 12322836, 12463249, 12395094, 12143776; rewrite: 12322836,
12059569). PatentAshikk found more than keyword in 2 runs (12479330 claims,
12347881 rewrite). In the other 12 the two tied.

| Cause | Evidence | Runs it can explain | Owner |
|---|---|---|---|
| **A1. Search terms lose exact identifiers** (Feature Parser) | v1 parser kept 1 of 24 formulas and codes and 13 of 194 numbers from the claims across the 10 cases (section 5.2); on 12463249 claims, keyword 67% vs PatentAshikk 0% with 0 of 11 formulas kept | claims runs with formulas or codes: 12322836, 12463249 (chemistry); does not explain the rewrite gaps (rewrites have almost no identifiers) | Ishaan (this PR) |
| **A2. Search never queries the invention as a whole** | Keyword search runs the whole input as one query; PatentAshikk only runs each feature's short terms and fuses afterwards (Kapil's v1 notes). Plausible for every gap, including the rewrite gaps on 12322836 and 12059569, where no identifiers were lost | all 6 | Kapil (Search) |
| **A3. Rewrite too close to the claims** | Overlap check flagged 12347881 (59%), 12143776 (46%), 12422494 (42%) | test validity of 3 rewrite runs, not a system miss | Rewrite owners |

**B. No system found any cited patent: 2 cases on claims** (12422494,
12506142) and 3 on rewrites (12143776, 12422494, 12506142). Not a PatentAshikk-specific
failure; the v1 summaries do not show why (data or a hard case). 26 of the
84 cited patents are outside the collection and can never be found; those
are excluded from recall.

**C. By domain** (PatentAshikk vs keyword, claims): chemistry 5% vs 37%,
electronics 16% vs 31%, medical 27% vs 31%. The gap is largest in chemistry,
where the claims carry the most formulas and codes, which fits cause A1.

What the saved summaries cannot show: which candidate list each feature
query returned. So for any single run, "lost terms" and "no whole-text query"
cannot be separated; the term-survival counts in section 5.2 isolate the
first one.

### 3.3 Quote and citation failures

- **Quote accuracy 100% and citation accuracy 100%** for PatentAshikk on both
  phrasings: no quote or citation was shown unverified.
- **Comparison dropped patents in 5 runs** (12395094 rewrite, 12463249 both,
  12479330 rewrite, 12506142 claims), recorded as "Invalid model output ...
  patent left out of the table". Kapil's notes trace these to the 2,048-token
  output limit (12 patents dropped; 5 on 12463249). Fixed in PR #30. They
  affect quotes and blocker accuracy, not Recall@20.
- **Report Writer removed statements in 2 runs** (12322836 rewrite,
  12347881 rewrite) that named a patent without citing it. The code check
  worked as designed.

## 4. The change

**What:** the Feature Parser keeps exact identifiers in the search terms.
- Prompt (`prompts/feature_parser.md`): every formula, compound name, code,
  and value with units or ranges is copied character for character as its own
  search term; generic phrases may be added but never replace it; no
  materials, components or values the input doesn't mention.
- Code (`patentscout/agents/feature_parser.py`): an identifier from the input
  (letters mixed with digits, such as `LiPF6` or `NCM811`) that a feature's
  text names but its terms dropped is added back. Only identifiers in the
  input are added, so the model cannot introduce new ones.

**Why:** cause A1 above. Keyword search scores on exact tokens; the keyword
index keeps `lipf6` and `ncm811` as single tokens, so a paraphrase like
"lithium salt" cannot match them.

**What it should not affect:** the vague-input early stop, the 3–8 feature
limits, invalid-output retry, and untrusted-text handling. All existing
Feature Parser tests still pass, plus 5 new ones.

**Other v1 changes going into the full run, by their owners:** Search adds a
whole-invention query (Kapil, cause A2) and the 8,192-token output limit
(PR #30). Rewrite owners revise the 3 flagged rewrites.

## 5. Before and after

As agreed with Kapil (2026-11-24), there is no separate rerun. The
before/after has two parts:

### 5.1 System level: full run vs v1, on the same 10 cases

The full run (`results/full/`, run id `full`, 30 cases, same model
`claude-haiku-5-5`) includes all 10 v1 cases, so its numbers on those cases
compared with v1 are the system before/after.

**Three fixes landed together, so the gain cannot be split between them.**
All three came from the v1 failure review (section 3):
1. Search now also queries with the whole invention text (Kapil, PR #32; cause A2).
2. The Feature Parser keeps exact formulas, codes and ranges (this change, PR #27; cause A1).
3. The output limit rose from 2,048 to 8,192 tokens (PR #30). This stopped
   dropped patents in Comparison; it does not affect Recall@20, which comes
   from Search.

Section 5.2 isolates fix 2 at the term level; recall cannot be credited to
it alone.

**Pooled Recall@20 on the 10 shared cases** (58 cited patents in the collection):

| Phrasing | System | v1 | Full run |
|---|---|---|---|
| claims | PatentAshikk | 14% (8 of 58) | **28% (16 of 58)** |
| claims | Keyword | 28% (16 of 58) | 28% (16 of 58) |
| claims | Single model | 22% (13 of 58) | 22% (13 of 58) |
| rewrite | PatentAshikk | 9% (5 of 58) | **22% (13 of 58)** |
| rewrite | Keyword | 21% (12 of 58) | 21% (12 of 58) |
| rewrite | Single model | 19% (11 of 58) | 19% (11 of 58) |

The keyword baseline found exactly the same patents in both runs. So the
gain comes from the fixes, not from easier cases. The single-model baseline
was rerun fresh (its costs and times differ) and happened to find the same
counts.

**What the gain means:**
- **Claims text: PatentAshikk caught up with keyword search; it did not beat
  it.** On the 10 shared cases both find 16 of 58. Across all 30 full-run
  cases they find the same number of cited patents on 29 of 30 cases (42 vs
  40 of 154 overall).
- **Rewrites: PatentAshikk finds more than keyword search.** It finds 13 vs 12
  of 58 on the 10 shared cases, and 31 vs 26 of 154 on all 30 cases. The
  single-model baseline finds 32 of 154 on rewrites across all 30, about the
  same as PatentAshikk.

**Per case, PatentAshikk** (cited patents found / in collection; keyword in brackets):

| Case | Domain | Phrasing | v1 | Full run | Hit v1 → full | Change |
|---|---|---|---|---|---|---|
| 12322836 | chemistry | claims | 1/5 (4) | 4/5 (4) | yes → yes | +3, matches keyword |
| 12322836 | chemistry | rewrite | 0/5 (4) | 4/5 (4) | no → yes | +4, matches keyword |
| 12347881 | chemistry | claims | 0/12 (0) | 0/12 (0) | no → no | 0 |
| 12347881 | chemistry | rewrite* | 1/12 (0) | 2/12 (0) | yes → yes | +1, above keyword |
| 12463249 | chemistry | claims | 0/3 (2) | 2/3 (2) | no → yes | +2, matches keyword |
| 12463249 | chemistry | rewrite | 1/3 (1) | 1/3 (1) | yes → yes | 0 |
| 12506142 | chemistry | claims | 0/3 (0) | 0/3 (0) | no → no | 0 |
| 12506142 | chemistry | rewrite | 0/3 (0) | 0/3 (0) | no → no | 0 |
| 12395094 | electronics | claims | 1/5 (4) | 4/5 (4) | yes → yes | +3, matches keyword |
| 12395094 | electronics | rewrite | 1/5 (1) | 1/5 (1) | yes → yes | 0 |
| 12422494 | electronics | claims | 0/5 (0) | 0/5 (0) | no → no | 0 |
| 12422494 | electronics | rewrite* | 0/5 (0) | 0/5 (0) | no → no | 0 |
| 12479330 | electronics | claims | 2/7 (1) | 1/7 (1) | yes → yes | **−1** |
| 12479330 | electronics | rewrite | 1/7 (1) | 1/7 (1) | yes → yes | 0 |
| 11938327 | medical | claims | 0/6 (0) | 0/6 (0) | no → no | 0 |
| 11938327 | medical | rewrite | 1/6 (1) | 0/6 (1) | yes → no | **−1, lost its only hit** |
| 12059569 | medical | claims | 4/5 (4) | 4/5 (4) | yes → yes | 0 |
| 12059569 | medical | rewrite | 0/5 (4) | 4/5 (4) | no → yes | +4, matches keyword |
| 12143776 | medical | claims | 0/7 (1) | 1/7 (1) | no → yes | +1, matches keyword |
| 12143776 | medical | rewrite* | 0/7 (0) | 0/7 (0) | no → no | 0 |

\* The rewrite text changed between v1 and the full run (revised after the
v1 overlap check), so these three rewrite rows don't compare like for like.

**Cases that got worse:**
- **12479330 claims (electronics): 2 → 1 of 7.** PatentAshikk now matches
  keyword search (1) instead of beating it. This case has formulas or codes
  in its claims (section 3.1), so the new exact-term queries, together with
  the whole-text query, which carries half the ranking weight
  (`search_full_text_share` 0.5), may have pushed one feature-specific match
  out of the top 20. Each feature still keeps its best result in the top 20.
  The saved summaries don't show which change caused it.
- **11938327 rewrite (medical): 1 → 0 of 6.** It lost its only hit, while
  keyword search still finds 1. This case has no formulas or codes, so my
  change does not touch it (section 5.2 shows feature counts for it moving
  by one between runs). The cause is likely run-to-run variation in the
  features, or the new result mix in Search. Not determinable from the
  summaries.

Seven runs improved, 2 got worse, and 11 stayed the same. Every gain brought
PatentAshikk up to keyword search's count, or above it on one rewrite. The
largest gains (12322836 and 12059569 rewrites, +4 each) are rewrites, where
no identifiers were lost (section 3.2). So the whole-text query (fix 1) is
the likelier source of those, and the claims-text gains on cases with
formulas (12322836, 12463249) fit fix 2.

### 5.2 This change alone: term survival on the v1 cases (2026-11-24)

Same inputs as v1, same model (`claude-haiku-5-5`), same 8,192-token limit;
only the Feature Parser differs: v1 = `main` at `101c470`, after = this
branch. One run per case and phrasing, 40 runs, no errors and no cut-offs.
A term is kept if it appears inside any feature's search terms.

**Claims text, totals over the 10 cases:**

| Exact input terms | v1 parser | After the change |
|---|---|---|
| Formulas and codes | 1 of 24 (4%) | **24 of 24 (100%)** |
| Numbers and ranges | 13 of 192 (7%) | 58 of 192 (30%) |
| Long technical words | 62 of 163 (38%) | 82 of 163 (50%) |

**Claims text, per case** (formulas and codes / numbers and ranges):

| Case | v1 parser | After |
|---|---|---|
| 12322836 | 0/1 · 2/11 | 1/1 · 9/11 |
| 12347881 | – · 0/10 | – · 0/10 |
| 12463249 | 0/11 · 0/28 | 11/11 · 16/28 |
| 12506142 | 1/7 · 10/22 | 7/7 · 17/22 |
| 12395094 | – · 1/15 | – · 4/15 |
| 12422494 | – · 0/9 | – · 2/9 |
| 12479330 | 0/3 · 0/23 | 3/3 · 10/23 |
| 11938327 | – · 0/28 | – · 0/28 |
| 12059569 | – · 0/18 | – · 0/18 |
| 12143776 | – · 0/28 | – · 0/28 |

**Rewrites:** formulas and codes 0/2 → 2/2 (12479330 only); long technical
words 26/55 in both versions. Rewrites have almost no identifiers, so the
change barely affects them, as expected.

**Did anything get worse?** Long technical words on 12322836 rewrite went
from 4/10 to 3/10, and on 12395094 rewrite from 4/8 to 3/8; feature counts
moved by at most 1 per case (for example 11938327 claims 8 → 7). These are
within the run-to-run variation seen on 12463249 (section 2). Output tokens
on claims rose 7% (15,542 → 16,690 over 10 runs).

**Limits:** one run per case; the three medical cases' claims numbers
stayed at 0 kept in both versions (they are mostly counts and dimensions
that the features describe in words); and term survival shows the terms
reach Search, not that recall improves. Recall is measured in 5.1.

Commit of the change: `e30d78c`. v1 run id: `v1`. Full-run id: `full` (results/full/, branch kapil/full-eval).
