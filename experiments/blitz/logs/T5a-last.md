Built eight fresh holdout2 pairs from public Vietnamese tender tables. The OLD PDFs re-render the source tables with Cairo, and the ground truth was recorded before either engine ran. Pairs 13–16 moved to DEV through the [dev3 split override](/home/truien/contract-diff-table-diff/experiments/blitz/ground_truth/splits/dev3.json). All 48 fixture PDFs and truth files for pairs 01–16 matched Git HEAD by SHA-256.

### Holdout2 aggregate

| Tree | Precision | Recall | F1 |
|---|---:|---:|---:|
| [baseline-int-h2](/home/truien/contract-diff-table-diff/experiments/blitz/results/baseline-int-h2.md) · `cfee62a` | 0.000000 | 0.000000 | 0.000000 |
| [candidate-h2](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-h2.md) · `99c73d3` | 0.232143 | 0.114537 | 0.153392 |

Both trees completed all eight holdout jobs. The baseline produced zero scored cell predictions. Both reports omit per-pair holdout results.

### Pair provenance and feature matrix

Grid sizes are body rows × columns, OLD → NEW. All eight pairs reorder, add, and delete rows and include formatting-only probes.

| Pair | Source PDF and page | Grid | Additional coverage |
|---|---|---:|---|
| 17 · Lai Châu infrastructure | `03_laichau_phuluc2_mau_hopdong.pdf`, p. 5 | 14×6 → 14×7 | Column reorder, VAT column, quantity and price fields filled, new merged cells |
| 18 · Lai Châu materials | `03_laichau_phuluc2_mau_hopdong.pdf`, p. 41 | 13×8 → 13×8 | Column reorder and replacement, duplicate row numbers, decimal-comma prices, percentage discounts, negative credit, merged total |
| 19 · Lạng Sơn floral services | `04_langson_ehsmt_trangtri_hoacanh.pdf`, pp. 48–52 | 33×7 → 33×8 | Column reorder, addition and deletion, duplicate service labels, quantity and unit edits, cleared deadline, repeated headers and interleaved prose |
| 20 · Lạng Sơn evaluation criteria | `04_langson_ehsmt_trangtri_hoacanh.pdf`, p. 40 | 4×3 → 4×3 | No ID column, column reorder and replacement, source row and header spans, borderless NEW |
| 21 · Nghệ An kiosk quote | `05_nghean_yeucau_baogia_kios.pdf`, p. 2 | 4×6 → 5×7 | Column reorder and addition, quantity edits, unit prices and amounts filled, negative discount, merged group heading |
| 22 · Nghệ An kiosk functions | `05_nghean_yeucau_baogia_kios.pdf`, pp. 4–5 | 66×3 → 59×3 | STT removed, acceptance column added, repeated step text, vertical merges, repeated headers and interleaved prose |
| 23 · Khánh Hòa goods quote | `01_khanhhoa_ehsmt_chaohang.pdf`, p. 8 | 4×8 → 4×8 | Column reorder and replacement, VND and USD, amount placeholders filled, merged total, borderless NEW |
| 24 · Khánh Hòa laptop specifications | `01_khanhhoa_ehsmt_chaohang.pdf`, pp. 15–16 | 46×2 → 46×3 | No ID column, verification column added, numeric, percentage and unit edits, blank filled and value cleared, merged headings, repeated headers and interleaved prose |

**Ground-truth ambiguity.** Duplicate labels, repeated kiosk steps, and blank template rows can support multiple matches from the PDFs alone. The oracle follows the authored edit history and assigns merged values to their anchor cells. Source bid prices were blank or placeholders, so the price scenarios exercise filling those fields. The scorer evaluates body-cell values and treats header replicas, pagination, prose, and styling as layout.