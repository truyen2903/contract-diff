# Technical Specification — Milestone 8 (`P6-TABLES`, Revision 4): Structure-Aware Table Diff, Evidence Propagation & Table-Aware Local Diff

- **Revision ID:** `rev4`
- **Previous Revision:** `.orchestration/specs/snapshots/rev3/M8-Phase6-table-diff-spec.md` (`bf90fad63bcf`) + `.orchestration/specs/snapshots/rev2/M8-Phase6-table-diff-spec.md` (`8fa67d16aaab`)
- **Depends On:** `M7` (`P5-RECOVERY`) — **STRICT SEQUENTIAL GATE (`X-2`)!**
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 4: `TableDiffResult` / `TableRowDiff` / `TableCellDiff` / `TableColumnMapping` in §1.1, Invariant **S8** in §3, isolated `table_cells` / `table_entities` budget in §4)
- **Author:** Antigravity (Master Orchestrator) — 100% Self-Contained Revision 4
- **Approval Status:** `RESOLVED_PENDING_REVIEW` (delta re-review by Claude Code)
- **Change Log (Rev 3 → Rev 4):**
  - Resolves **`R3-M8-1` (CRITICAL — S8 Risk Preservation)**: Owning `AlignedPair` priority MUST equal `max(row_prose_priority, max(t.review_priority for t in row.table_diffs))` and `warnings = union(...)` so a changed price in a table ALWAYS yields owning row **`CRITICAL`** (NEVER `MEDIUM`!). Row-level B3 `exclude_spans` applies **ONLY** to paired grids with **`table_status == "COMPLETE"`**; unpaired, `REFUSED_IRREGULAR`, and `INCOMPLETE_BUDGET` grids stay in row-level B3 (or enforce `>= max(assessed, HIGH)` + `TABLE_BUDGET_EXCEEDED` + `needs_review = True`; `REFUSED_IRREGULAR` stays in row B3 so refused grids never drop below today's severity!).
  - Resolves **`M8-1` (HIGH — 300-row vs 100-row `MAX_DIFF_PAIR_WORK` Contradiction)**: Added **Table-Aware Local Diff Projection** in M8 (§3.2) so paired structured `table_grids` project exact cell/row-gap `word_changes` directly into `row.word_changes` (skipping identical LIS-stable rows in $O(1)$ instead of triggering `17.8M > 2M` flat whole-article token product, while passing `validate_edits()` 100% identically WITHOUT raising any resource limit!). Also verified exact cell/entity counts for the 30-row and 300-row acceptance tests!
  - Resolves **`R3-X1` (HIGH)**: Restored 100% of dropped Revision 2 table alignment specifications verbatim (conservative refusal rules, 3-rule header detection, duplicate-safe 3-pass column matching, ordinal + value-column exclusion, `agree(K)` scoring + `agree == 0` fallback, Hash Join + content matching + Fenwick row LIS + `TABLE_ROW_MOVE`, `TableDiffResult` referencing `SHARED-DATA-MODEL.md` Rev 4 §1.1!).
- **Preserved Already-CLOSED Items from Rev 3:** `M8-2` (numeric/value-column exclusion from identity keys + `agree == 0` tie refusal), `M8-3` (added/deleted rows & columns flagged in ANY owning node + H3a8 cell guard).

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

### 2.3 Row Alignment, Move Detection & Cell-Level Semantic + Guard Evaluation (`M8-3`, `R3-M8-1`)
1. Join rows on $K^*$ in $O(R)$ time. For unmatched rows (or when no valid key / `agree == 0`), match remaining rows by exact non-ordinal row-tuple hash + quantized $L_2^2$ bipartite assignment on non-ordinal, non-value cell Jaccard similarity (`>= 0.50`, bounded by `table_cells`).
2. Run exact $O(R \log R)$ Fenwick `weighted_lis` on matched data-row indices `(old_row_idx, new_row_idx)` → rows outside the stable LIS receive `status = "MOVED"` / `"MOVED_AND_MODIFIED"` and emit `NodeRelation(relation_type="TABLE_ROW_MOVE")` conforming to all 8 `SDM-1` invariants (`dev_table_reorder`: `MOVE 1/1`!).
3. **Cell-Level B3 & H3a8 Safety Guard (`M8-3`, `R3-M8-1`):**
   - Every `MODIFIED` cell runs B3 entity extraction + `pair_entities` + `classify_pair` + **H3a8 `symmetric_unexplained_changes`** (catching `H6-1`, `H7-B1`, `H7-B2` inside table cells!), computing exact `cell.review_priority` (e.g., **`CRITICAL`** for changed price `MONEY_CHANGE`!), `cell.warnings`, and `cell.needs_review`.
   - Every `ADDED` / `DELETED` row (in ANY owning node: `TABLE`, `ARTICLE`, or `CLAUSE`!) runs B3 entity extraction (under `table_entities` budget) on its cells, sets `row_diff.warnings += ["TABLE_REQUIRES_MANUAL_REVIEW"]`, `row_diff.needs_review = True`, and `row_diff.review_priority = max("HIGH", entity_priority)` (escalating to **`CRITICAL`** if the added/deleted row contains `MONEY`, `PERCENTAGE`, or `MODALITY`!).
   - **`TableRowDiff.review_priority`** = `max(cell.review_priority)` (and `>= "HIGH"` if added/deleted); **`TableDiffResult.review_priority`** = `max(row_diff.review_priority)` (and `>= "HIGH"` if any column added/deleted or `table_status != "COMPLETE"`!).

---

## 3. True Budget Isolation, S8 Evidence Propagation & Table-Aware Local Diff (`M8-1`, `R3-M8-1`)

### 3.1 Conditional Span Exclusion & Localized Fair-Share Table Budget (`R3-M8-1`)
1. **Isolated Table Budget (`SHARED-DATA-MODEL.md` Rev 4 §4):**
   - `MAX_TABLE_CELLS_TOTAL = 4_000` (`budget.charge("table_cells", ...)`)
   - `MAX_TABLE_ENTITIES_TOTAL = 2_048` (`budget.charge("table_entities", ...)`)
   - Per-table fair share: `per_table_entity_cap = min(max_table_entities, max(256, max_table_entities // max(1, num_tables)))` (prevents one huge table from starving a smaller table).
2. **Scoped Incomplete Propagation & S8 Preservation (`R3-M8-1`):**
   - Run `table_diff` on paired grids FIRST (charging ONLY `table_cells` and `table_entities`).
   - **If `table_status == "COMPLETE"`:**
     - Add BOTH `old_grid.span` and `new_grid.span` to `exclude_spans` for row-level `extract_entities(node, parent, exclude_spans=...)` (preventing double-charging global `b3_entities = 512`!).
     - Propagate table evidence up to the owning `AlignedPair`:
       - `row.review_priority = max(row_prose_priority, max(t.review_priority for t in row.table_diffs))`
       - `row.warnings = sorted(set(row_prose_warnings) | union(t.warnings))`
       - `row.review_reasons = sorted(set(row_prose_reasons) | union(t.warnings) | table_material_reasons)`
       - `row.needs_review = bool(row.warnings)`
       *(Guarantees a changed price in an in-article table ALWAYS sets the owning `ARTICLE` row to **`CRITICAL`**, NEVER `MEDIUM`!)*
   - **If `table_status == "INCOMPLETE_BUDGET"`** (table cells/entities exceeded table budget):
     - Mark ONLY that `TableDiffResult` with `table_status = "INCOMPLETE_BUDGET"`, `warnings = ["TABLE_BUDGET_EXCEEDED", "TABLE_REQUIRES_MANUAL_REVIEW"]`, `review_priority = max(assessed_cells_priority, "HIGH")`, `needs_review = True`.
     - Exclude ONLY this over-budget grid from global `b3_entities` (so it CANNOT starve unrelated non-table `30 → 90 ngày` clauses!), propagate `max(assessed_cells_priority, "HIGH")` + `TABLE_BUDGET_EXCEEDED` + `TABLE_REQUIRES_MANUAL_REVIEW` + `needs_review = True` to the owning row, AND set `routing_metadata.processing_status = "PARTIAL"`, `limitations += ["TABLE_BUDGET_EXCEEDED"]`!
     - **All non-table clauses remain `semantic_stage.status == "COMPLETE"`** (so `30 → 90 ngày` stays `HIGH`, `DATE_OR_DURATION_CHANGE`, `COMPLETE`!).
   - **If `table_status == "REFUSED_IRREGULAR"` or unpaired:**
     - Do **NOT** add to `exclude_spans`! Row-level B3 scans the text normally so refused grids NEVER drop below baseline severity (`CRITICAL` on price edit!), while also carrying `IRREGULAR_TABLE_STRUCTURE` + `TABLE_REQUIRES_MANUAL_REVIEW` + `needs_review = True`!

### 3.2 Table-Aware Local Diff Projection (Solves `M8-1` 300-Row vs 100-Row `MAX_DIFF_PAIR_WORK` Contradiction!)
- **Root cause (`M8-1`):** `compact_alignment.py:101-104` rejects any paired row whose whole-body token product exceeds `MAX_DIFF_PAIR_WORK = 2,000,000` (a 100-row 5-col table hits `2,005,056`, 300 rows hits `17.8M`), BEFORE B3 even runs!
- **Exact Fix in M8 (`app/engines/compact_alignment.py` + `table_diff.py`):**
  For any paired owning row having paired structured `table_grids` (`table_status in ("COMPLETE", "INCOMPLETE_BUDGET")`):
  1. Run `diff_words` normally ONLY on non-grid prose spans (before, between, and after paired `table_grids`).
  2. Inside each paired structured `table_grid`, project exact `own_text`-offset `word_changes` directly into `row.word_changes` in ascending offset order:
     - **Unchanged LIS-stable rows** (`old_row_text == new_row_text`): emit `0` opcodes and charge `0` diff product (verified in $O(R)$ exact equality!).
     - **Modified LIS-stable rows:** diff cell-by-cell (or per-row if columns reordered — tiny ~100–900 token product per row!), shifting cell `word_changes` to exact `own_text` offsets!
     - **Contiguous non-LIS row gaps** (moved/added/deleted rows between consecutive LIS-stable rows): run `diff_words` if gap token product `<= MAX_DIFF_PAIR_WORK`, else emit one exact deterministic gap-spanning `replace` opcode (`old_gap_span → new_gap_span`) with `TABLE_REQUIRES_MANUAL_REVIEW`!
  3. **Invariants preserved:** Output passes `alignment.py:348` `validate_edits(old, new, row.word_changes)` **100% identically**; zero resource limits are raised (`MAX_DIFF_PAIR_WORK` stays `2,000,000`); a 300-row × 5-col structured table with edits completes in milliseconds!
  4. **Honest boundary:** Unstructured / `REFUSED_IRREGULAR` grids (`> 100` rows) cannot use structured row projection and remain subject to `MAX_DIFF_PAIR_WORK` until M9 removes the legacy product gate!

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_table_diff.py`:**
   - **Evidence propagation (`R3-M8-1`):** Changed price inside an in-article table sets owning `ARTICLE` row `review_priority == "CRITICAL"`, `needs_review == True`; changed price inside a **`REFUSED_IRREGULAR`** grid stays `CRITICAL` (never below today's baseline!).
   - **Feasible localized isolation (`M8-1`):**
     - `30-row × 3-money-col` in-article table (`180` cells, `180` entities `<= 2,048`) + unrelated `30 → 90 ngày` clause: BOTH stay `COMPLETE`, price edit → `CRITICAL`, `30 → 90 ngày` → `HIGH`!
     - `300-row × 5-col` in-article table (`1,500 <= 4,000` cells, `4` money cols → `2,400 > 2,048` `table_entities`) with 1 changed cell + unrelated `30 → 90 ngày` clause: succeeds HTTP 200 (does NOT hit `MAX_DIFF_PAIR_WORK`!), table sets `table_status == "INCOMPLETE_BUDGET"`, `processing_status == "PARTIAL"`, owning row `>= HIGH`, while non-table `30 → 90 ngày` clause stays `COMPLETE` (`HIGH`, `DATE_OR_DURATION_CHANGE`)!
   - **Numeric/value key exclusion (`M8-2`):** `Đơn giá | Hạng mục` and `Hạng mục | Đơn giá` swapped prices both report `MONEY_CHANGE` (`CRITICAL`), NOT swapped items!
   - **In-article added/deleted rows (`M8-3`):** Added money row in in-article table sets `TABLE_REQUIRES_MANUAL_REVIEW` + `CRITICAL` + `needs_review = True`.
   - `STT | Mã | SL` reorder, `dev_table_reorder` (`MOVE 1/1`), headerless/duplicate-header/merged-cell refusal, H3a8 cell guard (`giao năm triệu tập hồ sơ`, `số dư (25 000) điểm`, `bảo đảm trên đường hàng không bị hư hỏng`), frozen M2 `b3-v2` compat (`SDM-4`), `tests/test_safety_invariants.py` (`S1`–`S8`).
2. Frontend `evidence.ts` & `report.ts` render cell diffs and row moves with 100% `escapeHtml` + CSP; full pytest + `14/14` Phase A compat + `27/27` harness + Gate 6 `APPROVED`.
