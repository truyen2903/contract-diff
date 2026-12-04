All six fixes are done. **Scorer v2 passed all DEV gates**, and no pair regressed under either scorer. Evaluation covered pairs 01–40 only.

| DEV pairs | Scorer v2 micro F1 | Scorer v1 micro F1 |
|---|---:|---:|
| 01–24 | 0.970040 → **0.970040** | 0.928778 → 0.928778 |
| 25–32 | 0.876494 → **0.980892** | 0.866534 → 0.970276 |
| 33–40 | 0.772771 → **0.895018** | 0.592166 → 0.893238 |
| 01–40 | 0.891509 → **0.950717** | 0.830231 → 0.928553 |

The v2 baseline matched `attribution-33-40.json` across all 40 pairs. The legacy v1 score for 01–24 remains below 0.970. [Scorer v2 report](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t12.md) · [Scorer v1 report](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t12-v1.md)

### Fixes and regression coverage

| Fix | Status | Implementation and tests |
|---|---|---|
| F2 | Done | Same-page panel joining recognizes ordinal and Roman row residue at the first-column anchor. Tests cover residue plus a note, off-anchor text, and genuine captions. [Parser line 1464](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:1464) · [Tests line 19](/home/truien/contract-diff-table-diff/tests/test_table_diff_t12.py:19) |
| F3 | Done | Single-cell rows use cell similarity directly. `Miêu tả` is recognized as a header and key label, and duplicate-key groups can use an equal ordinal unique on both sides. [Similarity line 1129](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:1129) · [Key matching line 674](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:674) · [Tests lines 37](/home/truien/contract-diff-table-diff/tests/test_table_diff_t12.py:37) and [53](/home/truien/contract-diff-table-diff/tests/test_table_diff_t12.py:53) |
| F1 | Done | Fused headers split at gaps of at least 4 pt when every piece is a recognized label. Tests cover the threshold and an unrecognized fragment. [Parser line 928](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:928) · [Tests line 91](/home/truien/contract-diff-table-diff/tests/test_table_diff_t12.py:91) |
| F4 | Done | Accent folding supplies fallback matching evidence. Tests confirm the text edit is reported and distinct numeric values stay distinct. [Engine line 581](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:581) · [Tests line 37](/home/truien/contract-diff-table-diff/tests/test_table_diff_t12.py:37) |
| F5 | Done | Unique numbered captions disambiguate reordered grids after the content-evidence check. Tests cover reordered tables and unrelated grids with the same caption number. [Engine line 2160](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:2160) · [Tests line 102](/home/truien/contract-diff-table-diff/tests/test_table_diff_t12.py:102) |
| F6 | Done | Grouped headers establish leaf-column anchors for sparse form rows. Tests cover ordinal-only rows, text-only rows, wrapped cells, prose exclusion, and unlabelled placeholders. Numbered forms can also recover document alignment when a unique caption and grid content agree. [Parser line 954](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:954) · [Alignment line 599](/home/truien/contract-diff-table-diff/app/engines/clause_aligner.py:599) · [Tests line 125](/home/truien/contract-diff-table-diff/tests/test_table_diff_t12.py:125) |

### Per-pair cell F1

| Pair | Scorer v2 before → after | Scorer v1 before → after |
|---|---:|---:|
| 25 | 1.000 → 1.000 | 0.980 → 0.980 |
| 26 | 0.618 → 0.986 | 0.597 → 0.958 |
| 27 | 0.988 → 0.988 | 0.976 → 0.976 |
| 28 | 0.708 → 0.847 | 0.708 → 0.847 |
| 29 | 0.991 → 0.991 | 0.981 → 0.981 |
| 30 | 1.000 → 1.000 | 1.000 → 1.000 |
| 31 | 0.752 → 1.000 | 0.752 → 1.000 |
| 32 | 0.967 → 0.967 | 0.967 → 0.967 |
| 33 | 1.000 → 1.000 | 1.000 → 1.000 |
| 34 | 1.000 → 1.000 | 1.000 → 1.000 |
| 35 | 0.801 → 0.904 | 0.000 → 0.904 |
| 36 | 0.947 → 0.947 | 0.947 → 0.947 |
| 37 | 0.673 → 0.764 | 0.673 → 0.764 |
| 38 | 0.000 → 0.981 | 0.000 → 0.981 |
| 39 | 0.190 → 0.576 | 0.190 → 0.576 |
| 40 | 0.898 → 1.000 | 0.857 → 0.957 |

**Targeted verification:** 338 passed, including all 20 T12 regressions. Two TestClient tests were deselected. `git diff --check` passed.

**Blockers:** None. Residual misses include blank or unlabelled slots in pair 35 and the merged summary label in pair 38.