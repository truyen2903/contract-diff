T2 raised DEV cell F1 from **0.3004 to 0.9859**. All five root causes reproduced on DEV and have regression coverage.

| Root cause | DEV reproduction and fix | Regression |
|---|---|---|
| Fragmented PDF grids | DEV 01 split one schedule into three old grids and four new grids. Column anchors now preserve blank slots and attach wrapped text to its cell. [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:616) | [Blank and wrapped cells](/home/truien/contract-diff-table-diff/tests/test_table_diff_blitz.py:34) |
| Rows crossing page breaks | DEV 01 split rows across page-local grids. Panels with matching repeated headers and continuation evidence now share one row sequence. [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:815) | [Page-break continuation](/home/truien/contract-diff-table-diff/tests/test_table_diff_blitz.py:68) |
| Swapped table pairing | DEV 02, 03, and 05 cross-paired the East and West schedules. Pairing now requires a clear mutual match from content, labels, and nearby captions. [Engine](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:1248) | [Swapped and ambiguous schedules](/home/truien/contract-diff-table-diff/tests/test_table_diff_blitz.py:95) |
| Two-level headers | DEV 01 lost the lower labels needed to align reordered columns. The parser retains both levels and the engine aligns by leaf label. [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:769) · [Engine](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:142) | [Grouped header reorder](/home/truien/contract-diff-table-diff/tests/test_table_diff_blitz.py:57) |
| Duplicate and blank keys | The baseline rejected the business key on DEV 01’s recovered rows. Blank tuples now stay out of the key join, and duplicate tuples use supporting cells and occurrence order. Ambiguous rows stay unpaired. [Engine](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:369) | [Duplicate and ambiguous keys](/home/truien/contract-diff-table-diff/tests/test_table_diff_blitz.py:111) |

| Cell scores | Precision | Recall | F1 |
|---|---:|---:|---:|
| DEV before | 0.2004 | 0.6000 | 0.3004 |
| DEV after | 0.9722 | 1.0000 | 0.9859 |
| Holdout aggregate | 0.8443 | 0.9810 | 0.9075 |

DEV recovered all 350 expected cell changes, including all 40 numeric changes. The 20 explicit formatting-only probes produced zero false positives. Ten extra reports came from borderless rowspans whose geometry is indistinguishable from intentional blanks. The holdout aggregate had four exact cell misses, including two numeric misses. [Blockers](/home/truien/contract-diff-table-diff/experiments/blitz/BLOCKERS.md)

**Tests.** 259 targeted tests passed. The single full-suite run timed out after 60 seconds while entering Starlette’s `TestClient` in `test_zero_length_anchors_and_wire_exact_http_serialization`. A minimal FastAPI app reproduced the stall. The two documented flakes—the OS memory-limit test and the overlapping tall-box timing test—were unreached. [Full-suite log](/home/truien/contract-diff-table-diff/.pytest_cache/t2-full-suite.log)

[Harness JSON](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t2.json) · [Harness summary](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t2.md)