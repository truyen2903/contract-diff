Built the [Table-Diff harness](/home/truien/contract-diff-table-diff/experiments/blitz/README.md) and eight Vietnamese contract pairs with ground truth written before evaluation. Three pairs are marked as holdout and reserved from tuning. All changes are under `experiments/blitz/`.

Both comparison jobs completed on all eight pairs. Both trees were at `cfee62a` and produced identical accuracy scores. **Every pair failed the strict table, row, column, and cell checks.** Across all pairs, cell precision was **20.0%**, recall was **60.5%**, and micro-F1 was **0.301** (339 TP, 1,352 FP, 221 FN). Holdout micro-F1 was **0.302**. Peak worker RSS was **59.3 MiB**.

| Pair | Verdict on both trees | Cell TP / FP / FN | F1 |
|---|---|---:|---:|
| 01 Khối lượng trạm bơm | Fail | 45 / 180 / 25 | 0.305 |
| 02 Báo giá HVAC | Fail | 47 / 214 / 23 | 0.284 |
| 03 Tiến độ cầu | Fail | 47 / 151 / 23 | 0.351 |
| 04 Đường ống | Fail | 36 / 160 / 34 | 0.271 |
| 05 Bảo trì điện | Fail | 35 / 133 / 35 | 0.294 |
| 06 Mặt đường (holdout) | Fail | 41 / 182 / 29 | 0.280 |
| 07 Máy phát (holdout) | Fail | 49 / 196 / 21 | 0.311 |
| 08 Tiến độ xưởng (holdout) | Fail | 39 / 136 / 31 | 0.318 |

**Top five failure hypotheses from the dev pairs**

1. **Blank, merged, and wrapped cells fragment the grid.** The parser requires consecutive physical lines with equal column-cluster counts. The two-page scope table in pair 01 became three old grids and four new grids. [contract_parser.py](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:666)
2. **Rows that move across a page break lose their match.** Grid detection stops at page boundaries, and row alignment searches only within each paired grid. A changed page split can turn a moved row into a deletion and an addition. [contract_parser.py](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:670) · [table_diff.py](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:637)
3. **Table pairing follows position.** The engine paired the East and West payment schedules with each other after they swapped in pairs 02, 03, and 05. [table_diff.py](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:1209)
4. **Two-level headers lose their column labels.** Header detection examines row zero, and column alignment uses that one row for labels. Every evaluated scope fragment in the dev split reported `has_header: false`, leaving reordered columns to value overlap and positional fallback. [table_diff.py](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:91) · [table_diff.py](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:157)
5. **Duplicate or incomplete row keys weaken row matching.** The key selector rejects a candidate when any tuple is blank or duplicated. Most dev scope fragments had no selected business key, leaving reordered, edited rows to the tuple and similarity fallbacks. [table_diff.py](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:339) · [table_diff.py](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:419)

Chromium startup was blocked by the managed sandbox. The generator defaults to Playwright, and the saved PDFs use the Cairo/Pango fallback. All 16 PDFs reproduced byte-for-byte with that renderer. I reran both labels after correcting a scorer bug that dropped column coordinates. The fixture and ground-truth hashes stayed identical.

[Baseline JSON](/home/truien/contract-diff-table-diff/experiments/blitz/results/baseline-int.json) · [Candidate JSON](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-start.json)