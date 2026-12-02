# Technical Specification — Milestone 8 (Phase 6): Table Diff

- **Phase:** AEDD Phase 6 (**GATE PREREQUISITE:** ONLY begin implementation after Phases 1, 2, 3, 4, and 5 have ALL passed their Quality Gates!)
- **Resolves:** `dev_table_reorder` (`MOVE typed 0/1 → 1/1`), simple structured table row/column/cell differencing with exact source mapping
- **Author:** Antigravity (Master Orchestrator)
- **Status:** READY FOR CLAUDE CODE DESIGN CHALLENGE (Implementation GATED behind Phase 5 Quality Gate)

---

## 1. Scope & Conservative Boundaries (Master Prompt §7 Phase 6 & §8)

- **In scope:** Simple rectangular tables (pipe-delimited `|`, tab-delimited `\t`, or cleanly separated PDF grid/column lines) with uniform column count across rows.
- **Explicitly OUT of scope (refuse safely with `TABLE_REQUIRES_MANUAL_REVIEW`, never guess):**
  - Nested tables.
  - Complex `rowspan`/`colspan` merged cells whose grid structure cannot be deterministically verified.
  - Excel formula reconstruction from PDF.
  - Scanned/image-only tables.

---

## 2. Algorithmic Pipeline (`app/engines/table_diff.py`)

### 2.1 Grid Parsing & Validation (from Phase 1 `TABLE` Node)
Given `old_table_node` and `new_table_node`:
1. Parse each physical row line into cells with exact `own_text` character spans `{"text": str, "span": {"start": int, "end": int}}` + exact `source_locations` (`page`, `clean_start/end`, `raw_start/end`, `bbox`).
2. **Rectangular check:** Every row must have identical column count $C \ge 2$, and row count $R \ge 2$. If violated → return `None` (fallback to standard structured row diff + `TABLE_REQUIRES_MANUAL_REVIEW` + limitation `IRREGULAR_TABLE_STRUCTURE`).

### 2.2 Header Row Detection & Column Matching
1. Compare Row 0 against data rows: Row 0 is a header iff its cells are predominantly non-numeric labels distinct from data rows (or both sides share $\ge 50\%$ normalized cell headers on Row 0).
2. **Column alignment:** Match old columns $\{0 \dots C_{\text{old}}-1\}$ to new columns $\{0 \dots C_{\text{new}}-1\}$ by normalized header text (`NFC + casefold + whitespace collapse`); unmatched columns fall back to position-preserving matching only if exact column counts agree, else flagged `ADDED_COLUMN` / `DELETED_COLUMN`. Detect reordered columns explicitly!

### 2.3 Stable Row Key Identification & Hash Join
1. Scan aligned columns left-to-right for a **stable key column** $k^*$ satisfying:
   - Non-empty values in 100% of old data rows AND 100% of new data rows.
   - Strictly unique values within old data rows AND strictly unique values within new data rows.
   - Non-trivial intersection between old key set and new key set ($\ge 1$ shared key, e.g., column `"Mã"` with `"K7"`, `"K9"`, `"K4"` in `dev_table_reorder`!).
2. **Hash Join ($O(R)$):**
   - Join rows with identical normalized key value $v$ in $O(R)$ time.
   - For rows unmatched by key (or when no unique key column exists), fall back to bounded exact row-content hash matching + bipartite assignment on normalized row cell tuples (respecting `AlignmentBudget`).
3. **Row Move Detection:**
   - Run exact $O(R \log R)$ `weighted_lis` on matched data row indices `(old_row_idx, new_row_idx)` → rows outside the stable LIS are classified `MOVED` (if all matched cells equal) or `MOVED_AND_MODIFIED` (if any cell differs)!
   - On `dev_table_reorder` (`K7, K9, K4` → `K9, K4, K7`): row `K7` is uniquely identified as `MOVED` with exact `old_span` and `new_span` covering `"K7 | Khay tre | 14"` → **`MOVE typed 1/1`**!

### 2.4 Cell-Level Diff & Evidence Integration
- For each paired row `(old_row, new_row)` and each aligned column pair `(old_col, new_col)`:
  - Compare normalized cell text; if changed, emit cell diff record:
    `{row_key, old_row_index, new_row_index, column_header, old_cell_span, new_cell_span, old_text, new_text, word_changes, semantic_entities}`.
  - Numeric/currency/percentage/negation changes inside table cells run through B3 entity extraction + H3a5 `change_guard` so numeric cell edits NEVER pass silently!
  - Table rows retain `TABLE_REQUIRES_MANUAL_REVIEW` unless explicitly cleared by policy; never suppress safety warnings.

---

## 3. Complexity, Determinism & Acceptance Criteria

- **Complexity:** $O(R \cdot C)$ for parsing & Hash Join + $O(R \log R)$ for row LIS; bounded by `AlignmentBudget`.
- **Determinism:** 100% deterministic column matching, key selection (leftmost unique key column with max overlap), and LIS tie-breaking.
- **Acceptance Criteria:**
  1. `dev_table_reorder`: `MOVE typed 0/1 → 1/1`, exact source coordinates, deterministic.
  2. Dedicated `tests/test_table_diff.py`: row add, row delete, row reorder, column reorder, cell numeric edit (flags `MONEY_CHANGE`/`UNEXPLAINED_NUMBER_CHANGE`), duplicate keys fallback, irregular/merged table safe refusal (`TABLE_REQUIRES_MANUAL_REVIEW`, zero crash).
  3. Frontend & HTML export render table cell diffs cleanly with full `escapeHtml` + CSP.
