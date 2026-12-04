**L1 done.** `MAX_PARSE_TABLE_CELLS` is configurable by environment variable and defaults to 4,000 cells per document. A skipped grid makes the result `PARTIAL`. The UI and HTML report show how many grids were skipped on each side. [Config](/home/truien/contract-diff-table-diff/app/core/config.py:48) · [Parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:1758) · [Result status](/home/truien/contract-diff-table-diff/app/engines/compact_alignment.py:614) · [UI](/home/truien/contract-diff-table-diff/frontend/src/App.tsx:39) · [Report](/home/truien/contract-diff-table-diff/frontend/src/report.ts:116)

**L2 done.** The pre-T15 extractor reproduced both budget failures and all 15 prose misses. The cause was the parser’s table-end scan. A wrapped final cell could hide the next annex heading, causing the preceding node to absorb the annex. The fix preserves that boundary independently of the table-cell budget. [Parser fix](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:1793) · [A/B evidence](/home/truien/contract-diff-table-diff/experiments/blitz/bench_large/T20_CORRECTNESS.md:11)

| 500-page raised run | OLD | NEW before | NEW after |
|---|---:|---:|---:|
| Status | COMPLETE | PARTIAL | COMPLETE |
| Prose numeric | 120/120 | 113/120 | 120/120 |
| Negation | 70/70 | 62/70 | 70/70 |
| Table edits | 39/160 | 44/160 | 160/160 |
| Row operations | 13/50 | 16/50 | 50/50 |

All 152 table-bearing nodes paired, with zero `DELETED` alignments and no processing limitations. Under production settings, the 10- and 25-page pairs remained `PARTIAL` with no recall regression. The 10-page pair still hits the per-row pairing cap. The 25-page pair’s first over-limit entity charge went from 515 to 516 against the unchanged 512 cap. [500-page JSON](/home/truien/contract-diff-table-diff/experiments/blitz/bench_large/results/final-t20-fixed-synth_500.raised.json) · [Production results](/home/truien/contract-diff-table-diff/experiments/blitz/bench_large/T20_CORRECTNESS.md:33)

The cell sweep measured **0.219 s and 32 MiB** at 4k cells per document, and **24.175 s and 759 MiB** at 400k. The recommendation is **40 cells per page with a 4,000-cell floor**. The shipped default remains 4,000. [PARSE_CELLS.md](/home/truien/contract-diff-table-diff/experiments/blitz/bench_large/PARSE_CELLS.md)

**Verification:** 168 targeted Python tests and 27 frontend tests passed. An initial selector reached TestClient-bearing tests and was stopped. The final run excluded those two tests. No blockers, commits, or pushes.