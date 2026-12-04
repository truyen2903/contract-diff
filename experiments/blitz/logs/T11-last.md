T11 fixes all three reproduced regressions and passes both scoring gates. Every pair from 01–32 retained its exact T10 cell F1.

- **R1 — Staggered lines.** An overlapping page number, margin note, or total could eject the final table row. Staggered merging now requires multiple cell parts on both lines. The `300 → 350` edit is again a `MODIFIED` table row with `HIGH` review priority. [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:754) · [Regression test](/home/truien/contract-diff-table-diff/tests/test_table_diff_t11.py:18)
- **R2 — Tight row spacing.** A `1a` row 13–15 pt below row `1` could be absorbed into it. The wrap check now recognizes independent row keys and repeated numeric cells while preserving the 1.5× tolerance for description wraps. Deleting `1a` yields `DELETED`. Editing its price yields `DELETED` + `ADDED`, with row `1` unchanged. [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:871) · [Regression tests](/home/truien/contract-diff-table-diff/tests/test_table_diff_t11.py:58)
- **R3 — Repeated headers.** A one-line caption between tables with the same headers could produce one grid with duplicate keys. Captions and business-key restarts now keep those tables separate. Notes, continuation markers, and numbered subsections still join where supported. Pair 01 retained all three separate tables. [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:1317) · [Regression tests](/home/truien/contract-diff-table-diff/tests/test_table_diff_t11.py:102)

| Pairs | T10 F1 | T11 F1 |
|---|---:|---:|
| **01–24 micro** | **0.970040** | **0.970040** |
| 25 | 1.000000 | 1.000000 |
| 26 | 0.617801 | 0.617801 |
| 27 | 0.987952 | 0.987952 |
| 28 | 0.707692 | 0.707692 |
| 29 | 0.990566 | 0.990566 |
| 30 | 1.000000 | 1.000000 |
| 31 | 0.752475 | 0.752475 |
| 32 | 0.967033 | 0.967033 |
| **25–32 micro** | **0.876494** | **0.876494** |

**Verification.** 308 targeted tests passed, including 21 T11 cases. Three Starlette `TestClient` tests were excluded. The `candidate-t11` harness ran with `--max-pair 32 --scorer-version 2`. [Harness report](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t11.md)

**Blockers.** None remaining. Read-only Git metadata prevented creating the baseline worktree, so I verified the repros against a temporary source archive of `2b1bb6b` and removed it afterward. HEAD remains `1b63fca`.