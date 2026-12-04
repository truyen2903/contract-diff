`candidate-t7` completed all 24 DEV pairs. Under the same scorer v2, cell F1 rose from **0.833 to 0.919** on pairs 17–24 and held at **0.988** on pairs 01–16. Pairs 22 and 24 now match every expected table, row, column, and cell change. [Candidate report](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t7.md)

| DEV pairs | Integration baseline v2 | Pre-T7 v2 | T7 v2 | T7 cell TP / FP / FN |
| --- | ---: | ---: | ---: | ---: |
| 01–16 | 0.336 | 0.988 | 0.988 | 647 / 16 / 0 |
| 17–24 | 0.000 | 0.833 | 0.919 | 211 / 21 / 16 |

Scorer v2 uses the line bounding box when a full-line cell fits inside one column and word boxes are unavailable. It also counts parsed tables in explicitly added or deleted nodes. That second change recovers all **21 previously missed cells in each of pairs 12 and 16** on the pre-T7 engine as well as on the candidate. Both baselines were rerun with v2. [Rendered page evidence and root causes](/home/truien/contract-diff-table-diff/experiments/blitz/results/t7-findings.md)

| Pair | Published T6b v1 | Pre-T7 v2 | T7 v2 |
| --- | ---: | ---: | ---: |
| 01–08, each | 0.986 | 0.986 | 0.986 |
| 09 | 0.000 | 0.000 | 0.000 |
| 10 | 1.000 | 1.000 | 1.000 |
| 11 | 1.000 | 1.000 | 1.000 |
| 12 | 0.400 | 1.000 | 1.000 |
| 13 | 1.000 | 1.000 | 1.000 |
| 14 | 1.000 | 1.000 | 1.000 |
| 15 | 1.000 | 1.000 | 1.000 |
| 16 | 0.323 | 1.000 | 1.000 |
| 17 | 0.889 | 1.000 | 1.000 |
| 18 | 0.951 | 0.976 | 1.000 |
| 19 | 1.000 | 1.000 | 1.000 |
| 20 | 0.783 | 0.783 | 0.783 |
| 21 | 1.000 | 1.000 | 1.000 |
| 22 | 0.632 | 0.904 | 1.000 |
| 23 | 0.339 | 0.429 | 0.429 |
| 24 | 0.340 | 0.340 | 1.000 |

Pair 09 has zero expected and zero predicted cell changes, which the harness records as F1 0.000 and a strict pass.

**Verification.** 244 targeted tests passed, with two Starlette `TestClient` cases excluded. Nine new regression cases cover headerless fragments, repeated headers, wrapped rowspans, banner rows, numeric specification edits, ambiguous rows, simultaneous column changes, and scorer coverage. [Regression tests](/home/truien/contract-diff-table-diff/tests/test_table_diff_real.py)

**Remaining blockers.** The PDFs provide no unique link for the rewritten rows in pairs 20 and 23. The engine reports deletion and addition with `needs_review`, retaining the values on both sides. Pair 18 has exact cell scoring, but entirely blank ruled rows still prevent a strict row-mapping pass. [Blockers](/home/truien/contract-diff-table-diff/experiments/blitz/BLOCKERS.md)