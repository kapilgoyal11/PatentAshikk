# Evaluation run `v1`

Commit `26b1e9a`, model `claude-haiku-5-5`, 10 case(s), started 2026-11-24T00:10:54.537117+00:00. Budget cap $5.00, spent $0.97. Claims are limited to this test set.

Recall@20 counts ranks 1 to 20 only; PatentAshikk patents added by the Red Team's extra search are counted separately. "n/a" means the measure does not apply (keyword search has no quotes, blocker or report, and an agent that is still a stub is not scored) or there was nothing to score (for example, a run that stopped early made no quotes). A run with no blocker counts as a blocker miss.

## All cases

| Phrasing | System | Runs | Recall@20 (mean per case) | Recall@20 (pooled) | Hit rate | Quote accuracy | Blocker accuracy | Citation accuracy | Minutes per run | Cost per run |
|---|---|---|---|---|---|---|---|---|---|---|
| claims | keyword | 10 | 34% | 28% | 60% | n/a | n/a | n/a | 0.01 | $0.0000 |
| claims | single_model | 10 | 28% | 22% | 60% | 100% | 30% (10 named) | 98% | 0.41 | $0.0099 |
| claims | patentscout | 10 | 15% | 14% | 40% | 100% | 20% (10 named) | 100% | 3.78 | $0.0432 |
| rewrite | keyword | 10 | 24% | 21% | 60% | n/a | n/a | n/a | 0.00 | $0.0000 |
| rewrite | single_model | 10 | 22% | 19% | 50% | 98% | 20% (10 named) | 95% | 0.40 | $0.0085 |
| rewrite | patentscout | 10 | 9% | 9% | 50% | 100% | 20% (10 named) | 100% | 3.11 | $0.0353 |

## Per domain

| Domain | Phrasing | System | Runs | Recall@20 | Hit rate | Blocker accuracy | Not finished |
|---|---|---|---|---|---|---|---|
| chemistry | claims | keyword | 4 | 37% | 50% | n/a | 0 |
| chemistry | claims | single_model | 4 | 42% | 75% | 25% | 0 |
| chemistry | claims | patentscout | 4 | 5% | 25% | 25% | 0 |
| chemistry | rewrite | keyword | 4 | 28% | 50% | n/a | 0 |
| chemistry | rewrite | single_model | 4 | 30% | 75% | 25% | 0 |
| chemistry | rewrite | patentscout | 4 | 10% | 50% | 25% | 0 |
| electronics | claims | keyword | 3 | 31% | 67% | n/a | 0 |
| electronics | claims | single_model | 3 | 7% | 33% | 33% | 0 |
| electronics | claims | patentscout | 3 | 16% | 67% | 0% | 0 |
| electronics | rewrite | keyword | 3 | 11% | 67% | n/a | 0 |
| electronics | rewrite | single_model | 3 | 5% | 33% | 0% | 0 |
| electronics | rewrite | patentscout | 3 | 11% | 67% | 33% | 0 |
| medical | claims | keyword | 3 | 31% | 67% | n/a | 0 |
| medical | claims | single_model | 3 | 32% | 67% | 33% | 0 |
| medical | claims | patentscout | 3 | 27% | 33% | 33% | 0 |
| medical | rewrite | keyword | 3 | 32% | 67% | n/a | 0 |
| medical | rewrite | single_model | 3 | 27% | 33% | 33% | 0 |
| medical | rewrite | patentscout | 3 | 6% | 33% | 0% | 0 |

## Recall@20 per case

| Case | Domain | Cited in / outside collection | keyword (claims) | single_model (claims) | patentscout (claims) | keyword (rewrite) | single_model (rewrite) | patentscout (rewrite) |
|---|---|---|---|---|---|---|---|---|
| 12322836 | chemistry | 5 / 0 | 80% | 60% | 20% | 80% | 80% | 0% |
| 12347881 | chemistry | 12 / 4 | 0% | 8% | 0% | 0% | 8% | 8% |
| 12463249 | chemistry | 3 / 0 | 67% | 100% | 0% | 33% | 33% | 33% |
| 12506142 | chemistry | 3 / 0 | 0% | 0% | 0% | 0% | 0% | 0% |
| 12395094 | electronics | 5 / 2 | 80% | 20% | 20% | 20% | 0% | 20% |
| 12422494 | electronics | 5 / 1 | 0% | 0% | 0% | 0% | 0% | 0% |
| 12479330 | electronics | 7 / 1 | 14% | 0% | 29% | 14% | 14% | 14% |
| 11938327 | medical | 6 / 0 | 0% | 17% | 0% | 17% | 0% | 17% |
| 12059569 | medical | 5 / 0 | 80% | 80% | 80% | 80% | 80% | 0% |
| 12143776 | medical | 7 / 18 | 14% | 0% | 0% | 0% | 0% | 0% |

## Cited patents outside the collection

26 examiner-cited U.S. patents fall outside the collection and cannot be retrieved by any system; 58 are inside it and form the answer key.

## Memorization check (no tools)

0 of 20 answers named at least one examiner-cited patent from memory.

## Rewrite overlap with claims

Flagged (overlap above 40%): 12143776 (46%), 12347881 (59%), 12422494 (42%)

## Hand-checked measures

- **Feature-match accuracy:** n/a, not labelled yet, 45 rows waiting.
- **Valid misses:** n/a, not labelled yet, 50 rows waiting.
- **Report usefulness:** n/a, results/usefulness_ratings.csv has no ratings yet.

## Failed, skipped or incomplete runs

None.

## Runs that finished with recorded errors

These runs are scored above, but an agent or the baseline recorded an error (for example no final answer, or a patent left out of the comparison table).

- 12322836 / rewrite / patentscout: status awaiting_review; 1 error(s) (report_writer 1). First: Removed 1 statement(s) that still failed the checks after one re-ask: the text names patent numbers it does not cite: 9413031
- 12347881 / rewrite / patentscout: status awaiting_review; 1 error(s) (report_writer 1). First: Removed 1 statement(s) that still failed the checks after one re-ask: the text names patent numbers it does not cite: 10272949
- 12395094 / rewrite / patentscout: status awaiting_review; 1 error(s) (comparison 1). First: Invalid model output for patent 10903742 after 2 attempts (no JSON object in model output); patent left out of the table.
- 12463249 / claims / patentscout: status awaiting_review; 7 error(s) (comparison 5, report_writer 2). First: Invalid model output for patent 11967678 after 2 attempts (1 validation error for _ModelAnswer
- 12463249 / rewrite / patentscout: status awaiting_review; 1 error(s) (comparison 1). First: Invalid model output for patent 9178255 after 2 attempts (1 validation error for _ModelAnswer
- 12479330 / rewrite / patentscout: status awaiting_review; 1 error(s) (comparison 1). First: Invalid model output for patent 8957610 after 2 attempts (1 validation error for _ModelAnswer
- 12506142 / claims / patentscout: status awaiting_review; 4 error(s) (comparison 4). First: Invalid model output for patent 11821091 after 2 attempts (1 validation error for _ModelAnswer
