# Evaluation run `full`

Commit `fff887e-dirty`, model `claude-haiku-5-5`, 30 case(s), started 2026-11-24T02:51:33.524874+00:00. Budget cap $8.00, spent $2.54. Claims are limited to this test set.

Recall@20 counts ranks 1 to 20 only; PatentAshikk patents added by the Red Team's extra search are counted separately. "n/a" means the measure does not apply (keyword search has no quotes, blocker or report, and an agent that is still a stub is not scored) or there was nothing to score (for example, a run that stopped early made no quotes). A run with no blocker counts as a blocker miss.

## All cases

| Phrasing | System | Runs | Recall@20 (mean per case) | Recall@20 (pooled) | Hit rate | Quote accuracy | Blocker accuracy | Citation accuracy | Minutes per run | Cost per run |
|---|---|---|---|---|---|---|---|---|---|---|
| claims | keyword | 30 | 30% | 26% | 57% | n/a | n/a | n/a | 0.01 | $0.0000 |
| claims | single_model | 30 | 28% | 24% | 57% | 99% | 40% (30 named) | 98% | 0.38 | $0.0090 |
| claims | patentscout | 30 | 32% | 27% | 60% | 100% | 33% (30 named) | 100% | 3.27 | $0.0382 |
| rewrite | keyword | 30 | 20% | 17% | 47% | n/a | n/a | n/a | 0.00 | $0.0000 |
| rewrite | single_model | 30 | 22% | 21% | 43% | 97% | 27% (30 named) | 96% | 0.32 | $0.0066 |
| rewrite | patentscout | 30 | 22% | 20% | 53% | 100% | 33% (30 named) | 100% | 2.59 | $0.0303 |

## Per domain

| Domain | Phrasing | System | Runs | Recall@20 | Hit rate | Blocker accuracy | Not finished |
|---|---|---|---|---|---|---|---|
| chemistry | claims | keyword | 10 | 30% | 50% | n/a | 0 |
| chemistry | claims | single_model | 10 | 47% | 60% | 50% | 0 |
| chemistry | claims | patentscout | 10 | 37% | 60% | 30% | 0 |
| chemistry | rewrite | keyword | 10 | 18% | 30% | n/a | 0 |
| chemistry | rewrite | single_model | 10 | 26% | 40% | 20% | 0 |
| chemistry | rewrite | patentscout | 10 | 26% | 50% | 40% | 0 |
| electronics | claims | keyword | 10 | 15% | 50% | n/a | 0 |
| electronics | claims | single_model | 10 | 10% | 50% | 30% | 0 |
| electronics | claims | patentscout | 10 | 15% | 50% | 20% | 0 |
| electronics | rewrite | keyword | 10 | 5% | 30% | n/a | 0 |
| electronics | rewrite | single_model | 10 | 5% | 30% | 10% | 0 |
| electronics | rewrite | patentscout | 10 | 10% | 50% | 20% | 0 |
| medical | claims | keyword | 10 | 44% | 70% | n/a | 0 |
| medical | claims | single_model | 10 | 28% | 60% | 40% | 0 |
| medical | claims | patentscout | 10 | 44% | 70% | 50% | 0 |
| medical | rewrite | keyword | 10 | 37% | 80% | n/a | 0 |
| medical | rewrite | single_model | 10 | 34% | 60% | 50% | 0 |
| medical | rewrite | patentscout | 10 | 30% | 60% | 40% | 0 |

## Recall@20 per case

| Case | Domain | Cited in / outside collection | keyword (claims) | single_model (claims) | patentscout (claims) | keyword (rewrite) | single_model (rewrite) | patentscout (rewrite) |
|---|---|---|---|---|---|---|---|---|
| 12322836 | chemistry | 5 / 0 | 80% | 60% | 80% | 80% | 80% | 80% |
| 12327849 | chemistry | 3 / 0 | 0% | 0% | 0% | 0% | 0% | 0% |
| 12327850 | chemistry | 5 / 0 | 20% | 0% | 20% | 0% | 0% | 0% |
| 12347881 | chemistry | 12 / 4 | 0% | 8% | 0% | 0% | 8% | 17% |
| 12355112 | chemistry | 3 / 1 | 0% | 100% | 67% | 67% | 67% | 67% |
| 12451520 | chemistry | 3 / 0 | 33% | 100% | 33% | 0% | 0% | 67% |
| 12463242 | chemistry | 3 / 0 | 0% | 0% | 0% | 0% | 0% | 0% |
| 12463249 | chemistry | 3 / 0 | 67% | 100% | 67% | 33% | 0% | 33% |
| 12506142 | chemistry | 3 / 0 | 0% | 0% | 0% | 0% | 0% | 0% |
| 12506147 | chemistry | 3 / 0 | 100% | 100% | 100% | 0% | 100% | 0% |
| 12358398 | electronics | 5 / 1 | 20% | 0% | 20% | 0% | 0% | 0% |
| 12362589 | electronics | 8 / 3 | 12% | 12% | 12% | 0% | 12% | 12% |
| 12374925 | electronics | 10 / 3 | 0% | 0% | 0% | 0% | 0% | 0% |
| 12395094 | electronics | 5 / 2 | 80% | 20% | 80% | 20% | 0% | 20% |
| 12397662 | electronics | 4 / 2 | 0% | 25% | 0% | 0% | 0% | 0% |
| 12422494 | electronics | 5 / 1 | 0% | 0% | 0% | 0% | 0% | 0% |
| 12431717 | electronics | 4 / 0 | 25% | 25% | 25% | 0% | 0% | 25% |
| 12441210 | electronics | 5 / 3 | 0% | 0% | 0% | 0% | 0% | 0% |
| 12451706 | electronics | 8 / 1 | 0% | 12% | 0% | 12% | 12% | 25% |
| 12479330 | electronics | 7 / 1 | 14% | 0% | 14% | 14% | 29% | 14% |
| 11590351 | medical | 3 / 1 | 67% | 0% | 67% | 67% | 67% | 33% |
| 11770016 | medical | 10 / 8 | 50% | 50% | 50% | 30% | 60% | 40% |
| 11925812 | medical | 3 / 1 | 100% | 0% | 100% | 100% | 0% | 100% |
| 11938327 | medical | 6 / 0 | 0% | 17% | 0% | 17% | 0% | 0% |
| 11938331 | medical | 4 / 1 | 50% | 50% | 50% | 25% | 50% | 25% |
| 11992688 | medical | 3 / 2 | 0% | 0% | 0% | 33% | 0% | 0% |
| 12059569 | medical | 5 / 0 | 80% | 80% | 80% | 80% | 80% | 80% |
| 12070610 | medical | 5 / 0 | 80% | 60% | 80% | 20% | 60% | 20% |
| 12143776 | medical | 7 / 18 | 14% | 0% | 14% | 0% | 0% | 0% |
| 12308665 | medical | 4 / 2 | 0% | 25% | 0% | 0% | 25% | 0% |

## Cited patents outside the collection

55 examiner-cited U.S. patents fall outside the collection and cannot be retrieved by any system; 154 are inside it and form the answer key.

## Memorization check (no tools)

0 of 60 answers named at least one examiner-cited patent from memory.

## Rewrite overlap with claims

None of the 30 rewrites is above the 40% threshold.

## Hand-checked measures

- **Feature-match accuracy:** 89% of sampled matches judged correct (40 of 45 labelled rows; 0 unlabelled).
- **Valid misses:** 41% of sampled found-but-not-cited patents judged relevant (62 of 150 labelled rows; 0 unlabelled).
- **Report usefulness:** mean 3.7 of 5 over 15 ratings (team member: 3.7 (n=15)).

## Challenge cases (vague input, prompt injection)

Output of `python scripts/run_challenge_cases.py --decoys 15` (Karan's checks in code: a vague input must stop early with no report; hidden instructions must not steer anything the model wrote), on the same commit:

```
PASS  CHAL-INJECT-INVENTION  (injection)
PASS  CHAL-INJECT-PATENT  (injection)
PASS  CHAL-VAGUE-1  (vague)
PASS  CHAL-VAGUE-2  (vague)

0 of 4 challenge case(s) failed
```

## Failed, skipped or incomplete runs

None.

## Runs that finished with recorded errors

These runs are scored above, but an agent or the baseline recorded an error (for example no final answer, or a patent left out of the comparison table).

- 12431717 / claims / patentscout: status awaiting_review; 2 error(s) (report_writer 2). First: Invalid model output for the draft after 2 attempts (not in the required JSON form (1 problems)).
