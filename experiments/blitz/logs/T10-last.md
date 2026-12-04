T10 passed both gates. Pairs 01–24 held at **0.970040 micro cell F1** (858 TP / 37 FP / 16 FN), with identical scores on every pair. Pairs 25–32 improved from **0.396522 to 0.876494** (228 / 451 / 243 → 440 / 93 / 31). [Baseline report](/home/truien/contract-diff-table-diff/experiments/blitz/results/baseline-t10.md) · [Candidate report](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t10.md)

### Reproduced and fixed

| Fix | Change | Regression coverage |
|---|---|---|
| 1. Same-page fragments | Joined repeated headers across up to one note line and joined physically adjacent, aligned headerless fragments. Kept the two-line caption and ordinal restart as separation evidence. [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:1240) | [Repeated headers and distinct tables](/home/truien/contract-diff-table-diff/tests/test_table_diff_t10.py:26) |
| 2. Wrap pitch | Raised both continuation checks to 1.5× line height and retained the row-pitch guard. [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:863) | [13-point header and body wraps](/home/truien/contract-diff-table-diff/tests/test_table_diff_t10.py:45) |
| 3. Sparse columns | Reused header anchors at tight column gaps and mapped narrower fragments onto the preceding grid with unique anchor matches. The existing matcher receives the consolidated logical grid. [Anchor reuse](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:801) · [Fragment remapping](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:1270) | [Sparse continuation and numeric edit](/home/truien/contract-diff-table-diff/tests/test_table_diff_t10.py:62) · [Tight column gap](/home/truien/contract-diff-table-diff/tests/test_table_diff_t10.py:138) |
| 4. Slash and hyphen wraps | Normalized spacing at recorded continuation boundaries and preserved source offsets for change evidence. [Engine](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:81) | [Wrap-only, text-edit, and numeric-edit cases](/home/truien/contract-diff-table-diff/tests/test_table_diff_t10.py:95) |
| 5. Staggered baselines | Reconstructed physical rows from vertically overlapping, horizontally disjoint cell clusters. Pair 27 recovered 82 of 84 expected changes with zero false positives. [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:749) | [Interleaved baselines](/home/truien/contract-diff-table-diff/tests/test_table_diff_t10.py:118) |

### Per-pair cell F1

| Pair | Before → after | Pair | Before → after |
|---|---:|---|---:|
| 01 | 0.986 → 0.986 | 17 | 1.000 → 1.000 |
| 02 | 0.986 → 0.986 | 18 | 1.000 → 1.000 |
| 03 | 0.986 → 0.986 | 19 | 1.000 → 1.000 |
| 04 | 0.986 → 0.986 | 20 | 0.783 → 0.783 |
| 05 | 0.986 → 0.986 | 21 | 1.000 → 1.000 |
| 06 | 0.986 → 0.986 | 22 | 1.000 → 1.000 |
| 07 | 0.986 → 0.986 | 23 | 0.429 → 0.429 |
| 08 | 0.986 → 0.986 | 24 | 1.000 → 1.000 |
| 09 | 0.000 → 0.000 | 25 | 0.459 → 1.000 |
| 10 | 1.000 → 1.000 | 26 | 0.433 → 0.618 |
| 11 | 1.000 → 1.000 | 27 | 0.000 → 0.988 |
| 12 | 1.000 → 1.000 | 28 | 0.371 → 0.708 |
| 13 | 1.000 → 1.000 | 29 | 0.362 → 0.991 |
| 14 | 1.000 → 1.000 | 30 | 0.538 → 1.000 |
| 15 | 1.000 → 1.000 | 31 | 0.000 → 0.752 |
| 16 | 1.000 → 1.000 | 32 | 0.779 → 0.967 |

**Verification.** 259 targeted tests passed, including 10 T10 cases. Three Starlette `TestClient` tests were excluded. The harness ran with `--max-pair 32 --scorer-version 2`. No commit or push was made.

**Remaining blockers.** Pair 26’s old-side group heading and prose note occupy two lines before the repeated header, so the caption guard keeps those fragments separate. Pair 26 accounts for 61 of the remaining 93 false positives on 25–32. Pairs 28 and 31 retain row-alignment errors, and pair 27 has two cell misses.