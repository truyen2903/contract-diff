T9 fixed both header-rename cases and the false numeric warnings on unchanged cells. **Candidate-t9 matched candidate-t7 on every pair from 01–24 under scorer v2.**

- **H1.** PDF table pairing now uses both sides to recognize renamed headers. The Vietnamese relabeling and the English translation both retain their column mappings. The headerless-fragment tests pass.
- **H2.** Numeric review now follows mapped columns. Values in added or deleted columns are reviewed at table level, and the engine still checks amounts and units that span adjacent cells. A numeric edit in a moved row remains `MOVED_AND_MODIFIED` with `HIGH` or `CRITICAL` priority.

### Pair 10 before and after

| Row | Old → new index | Status | Priority before → after | Numeric warning before → after |
| --- | --- | --- | --- | --- |
| Gioăng cao su | 4 → 3 | `UNCHANGED` | `HIGH` → `LOW` | Yes → No |
| Bu lông neo | 1 → 4 | `MOVED` | `HIGH` → `MEDIUM` | Yes → No |
| Sơn chống gỉ | 3 → 0 | `MOVED` | `HIGH` → `MEDIUM` | Yes → No |
| Vải địa kỹ thuật, 620 → 680 | 0 → 1 | `MODIFIED` | `HIGH` → `HIGH` | Yes → Yes |

Pair 17 lost six false numeric warnings on unchanged or moved rows. Pairs 12 and 24 retained all four and nine numeric warnings, respectively. [Full before-and-after row tables for pairs 10, 12, 17, and 24](/home/truien/contract-diff-table-diff/experiments/blitz/results/t9-row-review.md)

### Scorer v2 cell F1

| Pairs | candidate-t7 | candidate-t9 | T9 TP / FP / FN |
| --- | ---: | ---: | ---: |
| 01–16 | 0.987786 | 0.987786 | 647 / 16 / 0 |
| 17–24 | 0.919390 | 0.919390 | 211 / 21 / 16 |
| 01–24 | 0.970040 | 0.970040 | 858 / 37 / 16 |

Per-pair F1 was identical for both candidates.

| Pairs | F1 |
| --- | ---: |
| 01, 02, 03, 04, 05, 06, 07, 08 | 0.986 |
| 09 | 0.000 |
| 10, 11, 12, 13, 14, 15, 16, 17, 18, 19 | 1.000 |
| 20 | 0.783 |
| 21, 22 | 1.000 |
| 23 | 0.429 |
| 24 | 1.000 |

Pair 09 had zero expected and predicted cell edits and passed. The existing strict verdict failures remain on 01–08, 11, 18, 20, and 23. [Scorer report](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t9.md)

**Tests:** Both defects reproduced before the engine changes. Seven cases were added in [test_table_diff_t9.py](/home/truien/contract-diff-table-diff/tests/test_table_diff_t9.py), covering both header renames, a headerless fragment, pair 10, and negative, percent, and currency edits in moved rows. The targeted run passed **699 tests**, with three Starlette TestClient cases deselected. The harness ran with `--max-pair 24`. No new blockers.