# Technical Specification — Milestone 8 (`P6-TABLES`, Revision 5): Structure-Aware Table Diff, Evidence Propagation & Whitespace-Safe Local Diff

- **Revision ID:** `rev5`
- **Previous Revision:** `.orchestration/specs/snapshots/rev4/M8-Phase6-table-diff-spec.md` (`c2cd94647e7a`)
- **Depends On:** `M7` (`P5-RECOVERY`) — **STRICT SEQUENTIAL GATE (`X-2`)!**
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 4, LOCKED `7e3308682434`: `TableDiffResult` / `TableRowDiff` / `TableCellDiff` / `TableColumnMapping` in §1.1, Invariant **S8** in §3, isolated `table_cells` / `table_entities` budget in §4)
- **Author:** Antigravity (Master Orchestrator) — 100% Self-Contained Revision 5
- **Approval Status:** `RESOLVED_PENDING_REVIEW` (micro-delta re-review by Claude Code on `R4-M8-1..4` ONLY)
- **Change Log (Rev 4 → Rev 5):**
  - Resolves **`R4-M8-1` (CRITICAL — Header Cells & Added/Deleted Columns):** Added full B3 entity + `pair_entities` + `classify_pair` + H3a8 guard evaluation on BOTH **changed header cells** (e.g., `Giá sau giảm 5% → Giá sau giảm 15%` → **`CRITICAL`**) AND **every cell of `ADDED`/`DELETED` columns** (e.g., deleting column `Đơn giá` with `5.000.000 đồng` → **`CRITICAL`**); restricted row-B3 `exclude_spans` strictly to cells/regions actually completely evaluated by `table_diff`!
  - Resolves **`R4-M8-2` (HIGH — Hierarchical Warning & `needs_review` Aggregation):** Mandated exact union propagation of warnings & `needs_review = bool(warnings)` from `TableCellDiff` → `TableRowDiff` → `TableDiffResult` (including header & column warnings) → owning `AlignedPair` so a modality-only cell change (`được từ chối → phải từ chối`) propagates `"CRITICAL_PRIORITY_CHANGE"` cleanly and returns **HTTP 200 `CRITICAL` + `needs_review = True`** (zero HTTP 500 validation failure!).
  - Resolves **`R4-M8-3` (HIGH — Whitespace-Token Safe Local Diff Projection):** Updated §3.2 so modified LIS-stable rows project `word_changes` via per-row whitespace-token `diff_words(old_row_text, new_row_text)` shifted by `row_start_offset` (keeping exact cell character spans inside `TableCellDiff`!), passing `validate_edits()` identically on **no-space PIPE (`M2|2.000.000|kg`), spaced PIPE, TAB, and PDF-geometry tables**! Added `DIFF_SEGMENT_APPROXIMATED` on gap-spanning fallback (`N4-6`).
  - Resolves **`R4-M8-4` (HIGH — Consistent Entity Charging Order, Over-Budget S8 & 300-Row Tests):** Stated explicitly that `table_entities` charges ONLY evaluated changed/added/deleted cells (changed headers, `MODIFIED` data cells, `ADDED`/`DELETED` columns & rows — NOT unchanged identical cells!) in priority-first order, and aligned §4 acceptance tests cleanly into Test A (`300-row × 5-col` with 1 changed price cell → `3,000 <= 4,000` cells, `2 <= 2,048` entities → **`COMPLETE` `CRITICAL`** without hitting `MAX_DIFF_PAIR_WORK`) AND Test B (`300-row × 5-col` with 300 modified 4-money-col rows = `2,400 > 2,048` `table_entities`, OR `450-row × 5-col` = `4,500 > 4,000` `table_cells` → **`INCOMPLETE_BUDGET`**, owning row **`>= max(assessed, P_base_or_HIGH)`** preserving `CRITICAL` on price edits, non-table `30 → 90 ngày` stays **`COMPLETE` `HIGH`**!).
- **Preserved Already-CLOSED Items:** `M8-2`, `M8-3`, `R3-X1`.

---

## 1. Scope & Conservative Refusal Rules (`R3-X1` Restored)

- **In scope:** Paired rectangular tables recognized by M4 (`CompactNode.table_grids`) with uniform column count $C \ge 2$ and row count $R \ge 2$. Multiple grids inside one `ARTICLE` / `CLAUSE` are paired in document order (by header/content similarity when `len > 1`, or index 0 when `len == 1`).
- **Explicit refusal rules (emit `TableDiffResult(table_status="REFUSED_IRREGULAR", warnings=["IRREGULAR_TABLE_STRUCTURE", "TABLE_REQUIRES_MANUAL_REVIEW"], needs_review=True)` — NEVER guess!):**
  1. Missing `table_grid` on either paired side, non-uniform column count (`min_cols != max_cols`), or $R < 2$ / $C < 2$.
  2. **Merged-cell / total-row heuristic refusal:** Refuse structured cell diff whenever:
     - `> 40%` of cells in any interior row (excluding a single final summary row starting with `Tổng` / `Cộng` / `Total`) are empty, **OR**
     - PDF `line_boxes` geometry (when available) shows any cell horizontal box `[x0, x1]` overlapping `>= 2` distinct column intervals from the header row!
  3. Nested tables, Excel formula reconstruction, scanned/image-only tables.
  4. **CRITICAL S8 Rule (`R3-M8-1`):** A `REFUSED_IRREGULAR` or unpaired grid is **NEVER** excluded from row-level B3 extraction (`exclude_spans` does NOT include it!), guaranteeing its changed prices/modalities stay at full baseline severity (`CRITICAL` for money changes!) alongside `TABLE_REQUIRES_MANUAL_REVIEW`!

---

## 2. Complete Table Alignment Algorithm (`app/engines/table_diff.py` — `R3-X1` Restored + `M8-2`)

### 2.1 Header Detection & Duplicate-Safe Column Alignment
1. **Header Row Detection (`has_header`):** Row 0 is a header row **iff** at least one deterministic rule holds:
   - (a) Old Row 0 and new Row 0 share $\ge 50\%$ normalized cell labels AND Row 0 differs from Row 1 on $\ge 1$ column; **OR**
   - (b) Every cell in Row 0 is non-numeric (`numeric_ratio(Row 0) == 0`) while data rows contain numeric/currency/date values (`numeric_ratio(Row 1..) > 0`); **OR**
   - (c) $\ge 2$ cells in Row 0 match the closed contract-header lexeme set (`stt, mã, tên, hạng mục, mô tả, đơn vị, đvt, số lượng, sl, đơn giá, thành tiền, giá trị, ghi chú, thời gian, tiến độ, item, code, description, unit, qty, quantity, price, amount, total, notes`).
   - Otherwise Row 0 is treated as a regular data row.
2. **Duplicate-Safe 3-Pass Column Alignment:**
   - Disambiguate duplicate header texts left-to-right as `(norm_header, occurrence_index)`.
   - **Pass 1:** Match exact `(norm_header, occurrence_index)` pairs across old and new (explicitly tagging `status="MOVED"` when relative order changed!).
   - **Pass 2 (remaining unmatched columns):** Score candidate `(old_col, new_col)` pairs by data-row cell-value Jaccard overlap; match via quantized $L_2^2$ assignment ONLY if Jaccard $\ge 0.50$.
   - **Pass 3 (positional fallback):** Allowed ONLY when unmatched columns share exact column index AND zero columns were reordered in Pass 1/2! Remaining columns emit `ADDED` / `DELETED` (`TABLE_REQUIRES_MANUAL_REVIEW`, `review_priority >= "HIGH"`, `needs_review = True`).

### 2.2 Ordinal + Numeric/Value-Excluded Business Key Selection (`M8-1` rev 1 + `M8-2` CLOSED)
1. **Exclude BOTH ordinal AND value columns from business identity keys:**
   - **Ordinal column exclusion:** Header matches `^(?:stt|tt|no\.?|#|số\s*thứ\s*tự)$` (case-insensitive), **OR** data-row values on BOTH sides form a strictly consecutive 1-step sequence (`1..R`, `0..R-1`, or Roman `I..R`).
   - **Value/measurement column exclusion (`M8-2`):** `>= 50%` of data cells parse as pure numbers, `MONEY`, `PERCENTAGE`, `DATE`, or `DURATION` — **UNLESS** the header explicitly matches the closed identifier header regex `^(?:mã|code|id|sku|số\s*hiệu|mã\s*hàng|mã\s*sp|item\s*code|part\s*no\.?)$` (case-insensitive)!
2. **Score Candidate Single or 2-Column Composite Keys:**
   - Collect all remaining eligible aligned columns $c$ whose values are non-empty and strictly unique within old data rows AND within new data rows, with $\ge 1$ shared key value.
   - If no single column qualifies, consider 2-column eligible pairs `(c1, c2)` ($c_1 < c_2$, capped at first 6 eligible columns → $\le 15$ pairs) jointly unique with $\ge 1$ shared tuple.
   - Score every candidate key $K$ by **non-key cell agreement** across key-joined rows:
     $$\text{agree}(K) = \sum_{(r_o, r_n) \in \text{join}(K)} \frac{1}{|C_{\text{non-key}}|} \sum_{k \in C_{\text{non-key}}} \mathbb{I}\!\big[\text{norm}(\text{cell}_{r_o, k}) = \text{norm}(\text{cell}_{r_n, k})\big].$$
   - **Refuse `agree == 0` ties (`M8-2`):** If `max_K agree(K) == 0`, refuse key-join (prevents swapping items on a pure price swap!) and use §2.3 content fallback! Otherwise pick $K^*$ maximizing `(\text{round}(\text{agree}(K) \cdot 10^6), |\text{join}(K)|, -|K|, -K)`.

### 2.3 Row Alignment, Move Detection & Complete Cell/Header/Column Semantic + Guard Evaluation (`M8-3`, `R4-M8-1`, `R4-M8-2`, `R4-M8-4`)
1. Join rows on $K^*$ in $O(R)$ time. For unmatched rows (or when no valid key / `agree == 0`), match remaining rows by exact non-ordinal row-tuple hash + quantized $L_2^2$ bipartite assignment on non-ordinal, non-value cell Jaccard similarity (`>= 0.50`, bounded by `table_cells`).
2. Run exact $O(R \log R)$ Fenwick `weighted_lis` on matched data-row indices `(old_row_idx, new_row_idx)` → rows outside the stable LIS receive `status = "MOVED"` / `"MOVED_AND_MODIFIED"` and emit `NodeRelation(relation_type="TABLE_ROW_MOVE")` conforming to all 8 `SDM-1` invariants (`dev_table_reorder`: `MOVE 1/1`!).
3. **Complete Priority-First Semantic & Guard Evaluation (`R4-M8-1`, `R4-M8-2`, `R4-M8-4`):**
   `table_entities` charges **ONLY** evaluated changed, added, or deleted cells (unchanged identical cells in unchanged/verbatim-moved rows charge `0` `table_entities`!) in the following deterministic priority-first order:
   - **(a) Changed Header Cells (`R4-M8-1`):** When `has_header == True`, for every aligned header pair where `old_header != new_header`, run B3 entity extraction + `pair_entities` + `classify_pair` + H3a8 `symmetric_unexplained_changes` (charging `table_entities`). A header edit like `Giá sau giảm 5% → Giá sau giảm 15%` emits `PERCENTAGE_CHANGE`, `review_priority = "CRITICAL"`, `"CRITICAL_PRIORITY_CHANGE"` in `header_warnings`, and `needs_review = True`!
   - **(b) `ADDED` / `DELETED` Columns (`R4-M8-1`):** For every `ADDED` or `DELETED` column in `columns`, extract B3 entities across ALL cells (header + data rows) of that column (charging `table_entities`), pass through exact unpaired production `pair_entities(old_e, [], del_op)` / `pair_entities([], new_e, add_op)` (with non-empty synthetic whole-cell opcode per M3 §1.3!) + `classify_pair`, set column warnings `{"TABLE_REQUIRES_MANUAL_REVIEW"} | entity_warnings` (including `"CRITICAL_PRIORITY_CHANGE"` whenever `MONEY`, `PERCENTAGE`, or `MODALITY` is present!), and `col_priority = max("HIGH", entity_priority)`. Deleting column `Đơn giá` with `5.000.000 đồng` yields **`CRITICAL`**!
   - **(c) `MODIFIED` Data Cells:** Every `MODIFIED` cell runs B3 entity extraction + `pair_entities` + `classify_pair` + **H3a8 `symmetric_unexplained_changes`** (catching `H6-1`, `H7-B1`, `H7-B2`, and modality edits like `được từ chối → phải từ chối` inside table cells!), computing exact `cell.review_priority`, `cell.warnings`, and `cell.needs_review = bool(cell.warnings)`.
   - **(d) `ADDED` / `DELETED` Data Rows (`M8-3`):** Every `ADDED` / `DELETED` row (in ANY owning node: `TABLE`, `ARTICLE`, or `CLAUSE`!) runs B3 entity extraction on its aligned-column cells (charging `table_entities`), runs exact unpaired `pair_entities` + `classify_pair`, sets `row_own_warnings = {"TABLE_REQUIRES_MANUAL_REVIEW"} | entity_warnings`, and `row_diff.review_priority = max("HIGH", entity_priority)` (escalating to **`CRITICAL`** with `"CRITICAL_PRIORITY_CHANGE"` if `MONEY`, `PERCENTAGE`, or `MODALITY` is present!).
4. **Mandatory Hierarchical Warning, Review & Priority Aggregation (`R4-M8-2`):**
   - `TableRowDiff.warnings = sorted(set(row_own_warnings) | union(c.warnings for c in row_diff.cells))`
   - `TableRowDiff.needs_review = bool(TableRowDiff.warnings)`
   - `TableRowDiff.review_priority = max([row_base_priority] + [c.review_priority for c in row_diff.cells])`
   - `TableDiffResult.warnings = sorted(set(table_own_warnings) | header_warnings | column_warnings | union(r.warnings for r in table.rows))`
   - `TableDiffResult.needs_review = bool(TableDiffResult.warnings)`
   - `TableDiffResult.review_priority = max([table_base_priority, header_priority, column_priority] + [r.review_priority for r in table.rows])` (with `table_base_priority >= "HIGH"` if any column/row added/deleted or `table_status != "COMPLETE"`).
   - *(Guarantees that any `CRITICAL` cell—including modality-only `được từ chối → phải từ chối`—propagates `"CRITICAL_PRIORITY_CHANGE"` strictly through `TableRowDiff.warnings` → `TableDiffResult.warnings` → owning `AlignedPair.warnings` so `needs_review == True` and `alignment.py` validation ALWAYS succeeds with HTTP 200!)*

---

## 3. True Budget Isolation, S8 Evidence Propagation & Whitespace-Safe Local Diff (`M8-1`, `R4-M8-1..4`)

### 3.1 Conditional Span Exclusion & Localized Fair-Share Table Budget (`R4-M8-1`, `R4-M8-2`, `R4-M8-4`)
1. **Isolated Table Budget (`SHARED-DATA-MODEL.md` Rev 4 §4):**
   - `MAX_TABLE_CELLS_TOTAL = 4_000` (`budget.charge("table_cells", old_rows * old_cols + new_rows * new_cols)` per paired grid)
   - `MAX_TABLE_ENTITIES_TOTAL = 2_048` (`budget.charge("table_entities", ...)` ONLY on evaluated changed/added/deleted cells in §2.3!)
   - Per-table fair share: `per_table_entity_cap = min(max_table_entities, max(256, max_table_entities // max(1, num_tables)))` (prevents one huge table from starving a smaller table).
2. **Scoped Incomplete Propagation & Strict Evaluated-Span Exclusion (`R4-M8-1`, `R4-M8-4`):**
   - Run `table_diff` on paired grids FIRST (charging ONLY `table_cells` and `table_entities`).
   - **If `table_status == "COMPLETE"`** (header + ALL added/deleted columns + ALL modified data cells + ALL added/deleted rows were fully assessed within budget!):
     - Add BOTH `old_grid.span` and `new_grid.span` to `exclude_spans` for row-level `extract_entities(node, parent, exclude_spans=...)` (safe because 100% of changed headers, columns, rows, and cells inside the grid were completely assessed in §2.3!).
     - Propagate table evidence up to the owning `AlignedPair`:
       - `row.review_priority = max(row_prose_priority, max(t.review_priority for t in row.table_diffs))`
       - `row.warnings = sorted(set(row_prose_warnings) | union(t.warnings for t in row.table_diffs))`
       - `row.review_reasons = sorted(set(row_prose_reasons) | union(t.warnings for t in row.table_diffs) | table_material_reasons)`
       - `row.needs_review = bool(row.warnings)`
   - **If `table_status == "INCOMPLETE_BUDGET"`** (either `table_cells > 4_000` OR `table_entities > per_table_entity_cap` during §2.3!):
     - **Priority-First Line Assessment on `table_cells` Overflow (`R4-M8-4`):** If `table_cells > 4_000` prevented full structured cell alignment, still evaluate B3 entities on the **changed/added/deleted grid lines** produced by §3.2 local diff up to `per_table_entity_cap` (charged to `table_entities`, NEVER global `b3_entities`!) so a changed price or modality inside an oversized table STILL escalates `assessed_max_priority` to **`CRITICAL`** (`CRITICAL_PRIORITY_CHANGE`)!
     - Mark ONLY that `TableDiffResult` with `table_status = "INCOMPLETE_BUDGET"`, `warnings = sorted(assessed_warnings | {"TABLE_BUDGET_EXCEEDED", "TABLE_REQUIRES_MANUAL_REVIEW"})`, `review_priority = max(assessed_max_priority, "HIGH")`, `needs_review = True`.
     - Exclude ONLY this over-budget grid from global `b3_entities` (so it CANNOT starve unrelated non-table `30 → 90 ngày` clauses!), propagate `t.review_priority` (`>= max(assessed_max_priority, HIGH)`) and `t.warnings` to the owning row, AND set `routing_metadata.processing_status = "PARTIAL"`, `limitations += ["TABLE_BUDGET_EXCEEDED"]`!
     - **All non-table clauses remain `semantic_stage.status == "COMPLETE"`** (so `30 → 90 ngày` stays `HIGH`, `DATE_OR_DURATION_CHANGE`, `COMPLETE`!).
   - **If `table_status == "REFUSED_IRREGULAR"` or unpaired:**
     - Do **NOT** add to `exclude_spans`! Row-level B3 scans the text normally so refused grids NEVER drop below baseline severity (`CRITICAL` on price edit!), while also carrying `IRREGULAR_TABLE_STRUCTURE` + `TABLE_REQUIRES_MANUAL_REVIEW` + `needs_review = True`!

### 3.2 Whitespace-Token Safe Table-Aware Local Diff Projection (Solves `M8-1` & `R4-M8-3`!)
- **Root causes (`M8-1` & `R4-M8-3`):**
  1. `compact_alignment.py:101-104` rejects whole-body token products `> MAX_DIFF_PAIR_WORK = 2,000,000` (100-row 5-col table = `2.0M`, 300-row = `15.3M`).
  2. `alignment.py:348` `validate_edits()` operates strictly on **whitespace-delimited tokens**, so emitting raw cell-span opcodes inside a no-space PIPE row like `M2|2.000.000|kg → M2|2.500.000|kg` fails `mismatched unchanged opcode prefix`!
- **Exact Whitespace-Safe Projection (`app/engines/compact_alignment.py` + `table_diff.py`):**
  Exact character-level cell spans stay in `TableCellDiff` (`old_span`, `new_span`). For projecting `row.word_changes` on any paired owning row having paired structured `table_grids` (`table_status in ("COMPLETE", "INCOMPLETE_BUDGET")`):
  1. Run `diff_words` normally ONLY on non-grid prose spans (before, between, and after paired `table_grids`).
  2. Inside each paired structured `table_grid`, align rows by line/LIS (every grid row line is separated by `\n`, which is a guaranteed whitespace boundary!) and project `word_changes` in ascending `own_text` offset order:
     - **Unchanged LIS-stable rows** (`old_row_line == new_row_line`): emit `0` opcodes and charge `0` diff product ($O(R)$ exact check!).
     - **Modified LIS-stable rows:** run **`diff_words(old_row_line, new_row_line)`** (per-row whitespace-token diff — tiny ~10–900 token product per row!) and shift every returned opcode's `old_span`/`new_span` by `(old_row_line_start, new_row_line_start)`! Works identically for no-space `M2|2.000.000|kg`, spaced `M2 | 2.000.000 | kg`, `TAB` tables, and `PDF_GEOMETRY` tables because every shifted opcode starts and ends strictly on whitespace-token boundaries!
     - **Contiguous non-LIS row gaps** (moved/added/deleted rows between consecutive LIS-stable rows): run `diff_words(old_gap_text, new_gap_text)` shifted by gap start if gap token product `<= MAX_DIFF_PAIR_WORK`; else emit one exact deterministic line-bounded gap-spanning `replace` opcode (`old_gap_span → new_gap_span`) AND emit **`DIFF_SEGMENT_APPROXIMATED`** + `TABLE_REQUIRES_MANUAL_REVIEW` + `needs_review = True` (`N4-6`)!
  3. **Invariants preserved:** Every projected `row.word_changes` passes `validate_edits(old, new, row.word_changes)` **100% identically** across no-space PIPE, spaced PIPE, TAB, and PDF-geometry tables; zero limits raised (`MAX_DIFF_PAIR_WORK = 2,000,000`); a 300-row × 5-col table finishes in milliseconds!
  4. **Honest boundary:** Unstructured / `REFUSED_IRREGULAR` grids (`> 100` rows) cannot use structured row projection and remain subject to `MAX_DIFF_PAIR_WORK` until M9 removes the legacy product gate!

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_table_diff.py`:**
   - **Header & Added/Deleted Column Safety (`R4-M8-1`):**
     - Deleting column `Đơn giá` containing `5.000.000 đồng`, `7.000.000 đồng` inside an in-article table stays **`CRITICAL`** + `needs_review == True`!
     - Editing header `Giá sau giảm 5% → Giá sau giảm 15%` inside an in-article table stays **`CRITICAL`** + `needs_review == True`!
   - **Modality-Only Cell Warning Aggregation (`R4-M8-2`):**
     - In-article table cell `được từ chối → phải từ chối` returns **HTTP 200**, owning row `review_priority == "CRITICAL"`, `"CRITICAL_PRIORITY_CHANGE"` in `warnings`, `needs_review == True` (zero HTTP 500!).
   - **Whitespace-Safe `validate_edits()` Projection (`R4-M8-3`):**
     - No-space PIPE (`M2|2.000.000|kg → M2|2.500.000|kg`), spaced PIPE, TAB, and PDF-geometry tables ALL pass `StructuredComparisonResponse.model_validate()` and `validate_edits()`!
   - **Consistent 30-Row & 300-Row Isolation & Over-Budget Tests (`M8-1`, `R4-M8-4`):**
     - **30-row × 3-money-col** in-article table (`180` cells, 1 edited price cell → `2` entities `<= 2,048`) + unrelated `30 → 90 ngày` clause: BOTH stay `COMPLETE`, price edit → `CRITICAL`, `30 → 90 ngày` → `HIGH`!
     - **300-row × 5-col single-edit test:** (`3,000 <= 4,000` total cells, 1 edited price cell at row 299 → `2 <= 2,048` entities) + unrelated `30 → 90 ngày` clause: succeeds **HTTP 200** (does NOT hit `MAX_DIFF_PAIR_WORK`!), `table_status == "COMPLETE"`, owning row **`CRITICAL`**, `30 → 90 ngày` **`COMPLETE` `HIGH`**!
     - **300-row × 5-col entity-budget overflow test:** 300 rows × 4 modified money columns (`2,400 > 2,048` evaluated `table_entities`) + unrelated `30 → 90 ngày` clause: hits isolated `table_entities` cap cleanly → `table_status == "INCOMPLETE_BUDGET"`, `TABLE_BUDGET_EXCEEDED`, `processing_status == "PARTIAL"`, owning row **`CRITICAL`** (`>= max(assessed, HIGH)`), while non-table `30 → 90 ngày` stays **`COMPLETE`** (`HIGH`, `DATE_OR_DURATION_CHANGE`)!
     - **450-row × 5-col cell-budget overflow test:** (`4,500 > 4,000` `table_cells`) with 1 edited price cell + unrelated `30 → 90 ngày` clause: hits isolated `table_cells` cap → `table_status == "INCOMPLETE_BUDGET"`, `TABLE_BUDGET_EXCEEDED`, `processing_status == "PARTIAL"`, priority-first diff-line assessment keeps owning row **`CRITICAL`** (`>= HIGH`), while `30 → 90 ngày` stays **`COMPLETE` `HIGH`**!
   - **Refused Irregular & Numeric Key & In-Article Added Row & H3a8 Cell Guard (`R3-M8-1`, `M8-2`, `M8-3`):** Changed price inside `REFUSED_IRREGULAR` grid stays `CRITICAL`; `Đơn giá | Hạng mục` and `Hạng mục | Đơn giá` swapped prices report `MONEY_CHANGE` (`CRITICAL`); added money row in in-article table sets `TABLE_REQUIRES_MANUAL_REVIEW` + `CRITICAL` + `needs_review = True`; `STT | Mã | SL` reorder, `dev_table_reorder` (`MOVE 1/1`), headerless/duplicate-header/merged-cell refusal, H3a8 cell guard (`giao năm triệu tập hồ sơ`, `số dư (25 000) điểm`, `bảo đảm trên đường hàng không bị hư hỏng`), frozen M2 `b3-v2` compat (`SDM-4`), `tests/test_safety_invariants.py` (`S1`–`S8`).
2. Frontend `evidence.ts` & `report.ts` render cell diffs and row moves with 100% `escapeHtml` + CSP; full pytest + `14/14` Phase A compat + `27/27` harness + Gate 6 `APPROVED`.
