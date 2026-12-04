Completed all six T14 findings. **225 targeted tests passed**, and all 40 scorer-v2 jobs passed the requested F1 gates. No blockers.

| Finding | Status | Change and regression coverage |
|---|---|---|
| 1. Caption matching | Done | Numbered grids use global assignment with caption labels as a tiebreaker within a 0.05 content-score margin. Tests cover insertion and deletion renumbering, identical-content reorders, and unrelated grids. [Engine](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:2167) · [Tests](/home/truien/contract-diff-table-diff/tests/test_table_diff_t14.py:31) |
| 2. Folding performance | Done | A bounded cache folds each distinct cell string once while cached. The test counts normalization calls. [Engine](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:583) · [Test](/home/truien/contract-diff-table-diff/tests/test_table_diff_t14.py:47) |
| 3. Repeated-header joins | Done | Residue must look like a short label. Numbered prose stays between separate tables, and pair 26 retains its score. [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:1479) · [Test](/home/truien/contract-diff-table-diff/tests/test_table_diff_t14.py:88) |
| 4. Sparse rows | Done | Bare single-letter Roman markers, signature lines, and datelines stay outside form rows. Tests retain punctuated Roman markers and legitimate totals. [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:1116) · [Tests](/home/truien/contract-diff-table-diff/tests/test_table_diff_t14.py:131) |
| 5. Vietnamese folding | Done | `Đ` and `đ` fold consistently for similarity. Tests verify folded equality, distinct amounts scoring `0.0`, and `tấn` → `tan` remaining visible in the diff. [Engine](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:583) · [Tests](/home/truien/contract-diff-table-diff/tests/test_table_diff_t14.py:64) |
| 6. Form recovery and fused headers | Done | Direct tests cover unrelated forms with the same caption and related forms without a caption. The fused-header test now checks the full header text. [Recovery tests](/home/truien/contract-diff-table-diff/tests/test_table_diff_t14.py:142) · [Header test](/home/truien/contract-diff-table-diff/tests/test_table_diff_t12.py:91) |

**Per-pair F1 changes:** none. Pair 26 held at `0.986111`, and pair 39 held at `0.576271` with both table mappings preserved.

| Pair range | Pooled F1 before → after | Floor |
|---|---:|---:|
| 01–24 | 0.970040 → 0.970040 | 0.970 |
| 25–32 | 0.980892 → 0.980892 | 0.980 |
| 33–40 | 0.895018 → 0.895018 | 0.895 |

[Scorer report](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t14.md) · [Raw results](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t14.json)