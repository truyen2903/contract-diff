Added eight deterministic pairs, 09–16, with cell expectations derived from the edit operations before engine evaluation. Verified all 24 legacy PDF and truth files are byte-identical. The ground-truth split override makes 06–08 DEV (`dev2`) while preserving their original JSON. DEV is now 01–12, and 13–16 are holdout. I widened pair 12’s numeric columns during PDF review and reran both evaluations with the same expected edits. [Split rules](/home/truien/contract-diff-table-diff/experiments/blitz/README.md)

### Dataset coverage

Table counts are per revision. Column counts span both revisions.

| Pair | Split | Tables | Columns | Features exercised |
|---|---|---:|---:|---|
| 01–07 | DEV, including dev2 | 3 | 5–9 | Shared legacy scenario with two similar schedules, a two-page table, merged headers and body cells, and simultaneous row and column edits |
| 08 | dev2 | 3 | 5–9 | Same legacy structure with repeated payment labels and less distinctive row values |
| 09 | DEV | 1 | 3 | Rules, styling, and line wraps change with **zero logical cell edits** |
| 10 | DEV | 2 | 3–6 | Column deletion, addition, and reorder together with row deletion, addition, and reorder |
| 11 | DEV | 4 | 4 | Long prose between tables, three near-identical tables reordered across pages, and a borderless table with three identical rows and no ID column |
| 12 | DEV | 3 | 3–12 | EU and US number formats, parenthesized negatives, decimal-comma percentages, USD/VND, m2/kg, blanks filled and cleared, merged header and body, a number edited inside a multiline sentence, and whole-table replacement |
| 13 | Holdout | 5 | 3–5 | Mixed schemas, table and row reorder, borderless table, and blank filled |
| 14 | Holdout | 1 | 5 | One logical table across three pages with repeated headers and changed page breaks |
| 15 | Holdout | 2 | 3–4 | Long prose, borderless table with identical rows and no ID column, blanks filled and cleared, and a formatting-only table |
| 16 | Holdout | 6 | 3–7 | Three near-identical tables reordered, merged header and body, mixed numeric formats, and whole-table replacement |

### Cell micro scores

“Before” uses the original DEV split, 01–05, from the same runs. “After” uses 01–12.

| Run | Split | Precision | Recall | F1 |
|---|---|---:|---:|---:|
| `baseline-int-wide` | DEV before | 0.200382 | 0.600000 | 0.300429 |
| `candidate-t2-wide` | DEV before | 0.972222 | 1.000000 | 0.985915 |
| `baseline-int-wide` | DEV after | 0.209436 | 0.595745 | 0.309919 |
| `candidate-t2-wide` | DEV after | 0.924171 | 0.957447 | 0.940514 |
| `baseline-int-wide` | New holdout aggregate | 0.204082 | 0.277778 | 0.235294 |
| `candidate-t2-wide` | New holdout aggregate | 0.393939 | 0.361111 | 0.376812 |

### DEV per pair

Cells are TP / FP / FN. Strict pass also requires correct table, row, and column mappings.

| Pair | Baseline cells | Candidate cells | Strict pass |
|---|---:|---:|---|
| 01 | 45 / 180 / 25 | 70 / 2 / 0 | Neither |
| 02 | 47 / 214 / 23 | 70 / 2 / 0 | Neither |
| 03 | 47 / 151 / 23 | 70 / 2 / 0 | Neither |
| 04 | 36 / 160 / 34 | 70 / 2 / 0 | Neither |
| 05 | 35 / 133 / 35 | 70 / 2 / 0 | Neither |
| 06 | 41 / 182 / 29 | 70 / 2 / 0 | Neither |
| 07 | 49 / 196 / 21 | 70 / 2 / 0 | Neither |
| 08 | 39 / 136 / 31 | 66 / 34 / 4 | Neither |
| 09 | 0 / 10 / 0 | 0 / 0 / 0 | Candidate |
| 10 | 21 / 0 / 0 | 21 / 0 / 0 | Both |
| 11 | 2 / 0 / 0 | 2 / 0 / 0 | Neither |
| 12 | 2 / 12 / 26 | 6 / 0 / 22 | Neither |

[Baseline report](/home/truien/contract-diff-table-diff/experiments/blitz/results/baseline-int-wide.md) · [Candidate report](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t2-wide.md)

### DEV failure classifications

- **01–08 baseline — engine bug.** The parser fragmented the main table into two to four grids per revision. On 02, 03, 05, 06, and 08, the engine also paired the East and West schedules by position and swapped their identities. [Baseline geometry parser](/home/truien/contract-diff-int/app/parsers/contract_parser.py:663) · [Baseline grid pairing](/home/truien/contract-diff-int/app/engines/table_diff.py:1209)
- **01–08 candidate — engine bug.** Each pair has two false changes where the visible `Khu A` text moves with the anchor of a vertically merged cell. The parser represents the covered position as blank, and cell comparison treats the anchor move as two value edits. Pair 08 also reports two edited rows as delete/add. Neither row received a business-key match, and the fallback excludes numeric columns that could help identify them. [Empty cell spans](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:699) · [Cell comparison](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:946) · [Row fallback](/home/truien/contract-diff-table-diff/app/engines/table_diff.py:545)
- **09 baseline — engine bug.** A line wrap split the revised table into two grids. The engine returned `Máy` for the unchanged `Máy đo áp lực` cell and emitted ten false changes overall. [Baseline geometry parser](/home/truien/contract-diff-int/app/parsers/contract_parser.py:663)
- **11 both — inherently ambiguous input.** Both engines found both cell edits and matched all four tables. They swapped the identities of two unchanged, visually identical rows. The PDFs provide no evidence to distinguish those two identities.
- **12 both — engine bug plus scorer coverage defect.** Both parsers missed the merged, multiline table and its `120` → `150` edit. The baseline also missed four ledger edits after matching only one of three rows. Both engines correctly returned `DELETED` and `ADDED` for the replacement at the node level. The scorer only consumes structured table diffs, so it counted all 21 replacement cells as misses. Scoring semantics were preserved. [Candidate geometry parser](/home/truien/contract-diff-table-diff/app/parsers/contract_parser.py:725) · [Baseline geometry parser](/home/truien/contract-diff-int/app/parsers/contract_parser.py:663) · [Scorer](/home/truien/contract-diff-table-diff/experiments/blitz/run_eval.py:219)