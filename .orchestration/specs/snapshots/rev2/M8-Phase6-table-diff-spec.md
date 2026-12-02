# Technical Specification — Milestone 8 (Phase 6): Structure-Aware Table Diff

- **Phase:** AEDD Phase 6 (**STRICT GATE:** implementation begins ONLY after Phases 1–5 / M2–M7 have ALL passed Quality Gates!)
- **Shared Contract:** Conforms strictly to `.orchestration/specs/SHARED-DATA-MODEL.md` (`b3-v2` `TableDiffResult` + `NodeRelation(TABLE_ROW_MOVE)` + isolated table budget)
- **Resolves:** `dev_table_reorder` (`MOVE typed 0/1 → 1/1`), structured row/column/cell diff with exact source mapping, plus Claude Design Challenge findings `M8-1`, `M8-2`, `M8-3`, `C-1`, `C-2`, `C-4`
- **Author:** Antigravity (Master Orchestrator) — Revision 2 (post-Claude Design Challenge)
- **Status:** `DESIGN_CHALLENGE_REQUIRED` (batched into Claude Master Package #02)

---

## 1. Scope & Precise Conservative Refusal Rules (Resolves `M8-3`)

- **In scope:** Rectangular tables recognized by M4 (`CompactNode.table_grid`) with uniform column count $C \ge 2$ and row count $R \ge 2$.
- **Explicit refusal rules (emit `table_diff = None`, `IRREGULAR_TABLE_STRUCTURE` + `TABLE_REQUIRES_MANUAL_REVIEW`, `needs_review = True`; never guess):**
  1. Missing `table_grid` on either paired side, or non-uniform column counts (`min_cols != max_cols`), or $R < 2$ / $C < 2$.
  2. **Merged-cell / total-row heuristic refusal (`M8-3`):** Because plain pipe/tab text can hide `colspan`/`rowspan` behind empty cells, explicitly refuse structured diff whenever:
     - `> 40%` of cells in any interior row (excluding a single final summary row starting with `Tổng` / `Cộng` / `Total`) are empty, OR
     - PDF `line_boxes` geometry (when available) shows any cell horizontal box `[x0, x1]` overlapping `>= 2` distinct column intervals from the header row!
  3. Nested tables, Excel formula reconstruction, scanned/image-only tables.
  4. Table exceeding dedicated table budget (`R * C > MAX_TABLE_CELLS_TOTAL` or cell entities `> MAX_TABLE_ENTITIES_TOTAL`): emit `TABLE_BUDGET_EXCEEDED` + `TABLE_REQUIRES_MANUAL_REVIEW` on that table ONLY (`M8-2`)!

---

## 2. Algorithmic Pipeline (`app/engines/table_diff.py`)

### 2.1 Precise Header Row Detection & Duplicate-Safe Column Alignment (Resolves `M8-3`)
1. **Header Detection (`has_header`):** Row 0 is classified as a header row **iff** at least one deterministic rule holds:
   - (a) Both old Row 0 and new Row 0 share $\ge 50\%$ normalized cell labels AND Row 0 differs from Row 1 on $\ge 1$ column; **OR**
   - (b) Every cell in Row 0 is non-numeric (`numeric_ratio(Row 0) == 0`) while data rows contain numeric/currency/date values (`numeric_ratio(Row 1..) > 0`); **OR**
   - (c) $\ge 2$ cells in Row 0 match the closed contract-header lexeme set (`stt, mã, tên, hạng mục, mô tả, đơn vị, đvt, số lượng, sl, đơn giá, thành tiền, giá trị, ghi chú, thời gian, tiến độ, item, code, description, unit, qty, quantity, price, amount, total, notes`).
   - Otherwise, Row 0 is treated as a regular data row (no false header on all-text headerless tables!).
2. **Duplicate-Safe Column Alignment (`M8-3`):**
   - Disambiguate duplicate header texts as `(norm_header, occurrence_index)` left-to-right so two identical headers never collide.
   - Pass 1: Match unique `(norm_header, occurrence_index)` pairs identically across old and new (explicitly recording reordered columns!).
   - Pass 2 (remaining unmatched columns): Score candidate `(old_col, new_col)` pairs by cell-value Jaccard overlap across data rows; match via quantized $L_2^2$ assignment ONLY if Jaccard $\ge 0.50$.
   - Pass 3 (positional fallback): Allowed ONLY when unmatched columns share exact identical column index AND zero columns were reordered in Pass 1/2! Remaining columns emit explicit `ADDED_COLUMN` / `DELETED_COLUMN`.

### 2.2 Ordinal-Excluded Key Selection Maximizing Non-Key Agreement (Resolves `M8-1` CRITICAL)
1. **Exclude monotonic ordinal columns (`M8-1`):**
   A column $c$ is classified as an **ordinal index column** (and EXCLUDED from identity key selection!) if:
   - Its header matches `^(?:stt|tt|no\.?|#|số\s*thứ\s*tự)$` (normalized casefold), **OR**
   - On BOTH old and new sides, its data-row values form a strictly consecutive 1-step sequence (`1, 2, ..., R` or `0, 1, ..., R-1` with optional `.`/`)`, or Roman `I, II, ..., R`).
   *(Counterexample resolved: `STT | Mã | SL` with `1|K7|14, 2|K9|28` → `1|K9|28, 2|K7|14`: `STT` is excluded; `Mã` is chosen → detects pure row reorder instead of two fake edits!)*
2. **Select Optimal Business Key (Single or 2-Column Composite):**
   - Collect all non-ordinal aligned columns $c$ whose values are non-empty and strictly unique within old data rows AND within new data rows, with $\ge 1$ shared key value.
   - If no single column qualifies, consider 2-column non-ordinal pairs `(c1, c2)` ($c_1 < c_2$, capped at first 6 non-ordinal columns -> at most 15 pairs) that are jointly unique with $\ge 1$ shared tuple.
   - Score every candidate key $K$ by **non-key cell agreement** across key-joined rows:
     $$\text{agree}(K) = \sum_{(r_o, r_n) \in \text{join}(K)} \frac{1}{|C_{\text{non-key}}|} \sum_{k \in C_{\text{non-key}}} \mathbb{I}\!\big[\text{norm}(\text{cell}_{r_o, k}) = \text{norm}(\text{cell}_{r_n, k})\big].$$
   - Select key $K^*$ maximizing deterministic tuple `(\text{round}(\text{agree}(K) \cdot 10^6), |\text{join}(K)|, -|K|, -K)`!
3. **Hash Join + Content Fallback + Row Move Detection:**
   - Join rows on $K^*$ in $O(R)$ time.
   - For rows unmatched by key (or when no valid non-ordinal key exists — e.g. `STT`-only table or duplicate keys), match remaining rows using exact non-ordinal row-tuple hash + quantized $L_2^2$ bipartite assignment on non-ordinal cell Jaccard similarity (`>= 0.50`, bounded by `MAX_TABLE_CELLS_TOTAL`).
   - Run exact $O(R \log R)$ Fenwick `weighted_lis` on matched data-row indices `(old_row_idx, new_row_idx)` -> rows outside the stable LIS are classified `MOVED` (or `MOVED_AND_MODIFIED`) and emit **`NodeRelation(relation_type="TABLE_ROW_MOVE")`** with exact row `EvidenceRef` spans (`dev_table_reorder`: `MOVE typed 1/1`!).

### 2.3 Strict Schema (`b3-v2`) & Isolated Table Budget (Resolves `M8-2`, `C-2`, `C-4`)
```python
class TableColumnMapping(CompactModel):
    old_col: Offset | None = None
    new_col: Offset | None = None
    old_header: str | None = None
    new_header: str | None = None
    status: Literal["MATCHED", "MOVED", "ADDED", "DELETED"]


class TableCellDiff(CompactModel):
    col_index_old: Offset | None = None
    col_index_new: Offset | None = None
    column_header: str | None = None
    old_span: Span | None = None
    new_span: Span | None = None
    old_text: str | None = None
    new_text: str | None = None
    word_changes: list[WordChange] = Field(default_factory=list)
    entity_deltas: list[EntityDelta] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    needs_review: bool = False


class TableRowDiff(CompactModel):
    row_key: str | None = None
    old_row_index: Offset | None = None
    new_row_index: Offset | None = None
    old_row_span: Span | None = None
    new_row_span: Span | None = None
    status: Literal["UNCHANGED", "MODIFIED", "MOVED", "MOVED_AND_MODIFIED", "ADDED", "DELETED"]
    cell_diffs: list[TableCellDiff] = Field(default_factory=list)


class TableDiffResult(CompactModel):
    has_header: bool
    key_columns: list[Offset] = Field(default_factory=list)
    columns: list[TableColumnMapping]
    rows: list[TableRowDiff]
    warnings: list[str] = Field(default_factory=list)
```
- Declared as `table_diff: TableDiffResult | None = None` on `AlignedPair` (`extra="forbid"` compliant!).
- **Isolated Table Budget (`SHARED-DATA-MODEL.md §4`):** `MAX_TABLE_CELLS_TOTAL = 4_000`, `MAX_TABLE_ENTITIES_TOTAL = 2_048` — completely independent of global `MAX_B3_ENTITIES_TOTAL = 512`! A 200-row × 3-money-column table NEVER forces non-table clauses into `INCOMPLETE_BUDGET`!
- **Global Safety Invariant (`C-2`, `M8-3`):** Every `MODIFIED` cell runs B3 entity extraction + **H3a6 3-gate `change_guard`** (fixing `A-B1` inside table cells!). Any cell with `needs_review = True` propagates its warnings to `table_diff.warnings` and the owning `AlignedPair.warnings` / `needs_review = True`.

---

## 3. Verification & Acceptance Criteria
1. **`tests/test_table_diff.py`:**
   - `STT | Mã | SL` reorder with renumbered `STT` (`1|K7|14, 2|K9|28` → `1|K9|28, 2|K7|14`): excludes `STT`, selects `Mã`, emits `TABLE_ROW_MOVE`, zero false cell edits (`M8-1`).
   - `STT`-only table & duplicate-key table fall back cleanly to content matching (`M8-1`).
   - `dev_table_reorder`: `MOVE typed 1/1`, valid `NodeRelation(TABLE_ROW_MOVE)` passing `StructuredComparisonResponse.model_validate` (`M8-3`).
   - 200-row × 3-money-column table + regular clauses: non-table clauses remain `COMPLETE` (NOT `INCOMPLETE_BUDGET`); oversized table > budget degrades gracefully with `TABLE_BUDGET_EXCEEDED` (`M8-2`).
   - Headerless all-text table, duplicate headers, renamed+reordered columns, and merged-cell refusal cases (`M8-3`).
   - Safety invariant (`C-2`): cell edit `"khách hàng không hủy"` → `"khách hàng hủy"` and `"(5.000)"` → `"5.000"` flag `needs_review = True`.
2. Frontend `evidence.ts` & `report.ts` render cell diffs and row moves with 100% `escapeHtml` + CSP.
3. Full pytest + `14/14` Phase A compat + `27/27` benchmark harness + Claude Gate 6 `APPROVED`.
