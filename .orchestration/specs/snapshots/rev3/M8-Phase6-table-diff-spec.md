# Technical Specification — Milestone 8 (`P6-TABLES`, Revision 3): Structure-Aware Table Diff & Localized Table Budget Isolation

- **Phase:** AEDD Phase 6 (**STRICT GATE (`X-2`):** implementation begins ONLY after `M7` Phase 5 passes Gate 6 & commits!)
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 3: isolated `table_cells` / `table_entities` budget, `SDM-1` `TABLE_ROW_MOVE` invariants, H3a7 conservative `change_guard`)
- **Already Verified Sound by Claude:** Ordinal column (`STT`/`1..R`) exclusion (`M8-1` rev 1), header/duplicate-header/merged-cell refusal framework.
- **Revision 3 Fixes:** Resolves Claude Package #02 findings **`M8-1` (CRITICAL)**, **`M8-2` (MEDIUM)**, **`M8-3` (MEDIUM)**, and User Directive §11 (*Localized Table Budget & Scoped Incomplete Status Propagation*)
- **Author:** Antigravity (Master Orchestrator) — Revision 3
- **Status:** `RESOLVED_PENDING_REVIEW` (awaiting Claude Revision 3 Design Re-Challenge)

---

## 1. True Table Budget Isolation & Scoped Incomplete Status Propagation (Resolves `M8-1` CRITICAL & User §11)

- **Why Revision 2 failed (`M8-1`):** M4 retains table lines inside the owning `ARTICLE`/`CLAUSE`'s `own_text`. Row-level B3 `extract_entities(node)` still scanned the entire `own_text`, so a 30-row × 3-money-column in-article table exceeded `MAX_B3_ENTITIES_PER_NODE = 64` and `MAX_B3_ENTITIES_TOTAL = 512`, forcing the ENTIRE document's `semantic_stage` to `INCOMPLETE_BUDGET` (`UNASSESSED`) even for an unrelated `30 → 90 ngày` clause!
- **Exact Architectural Fix (Span Exclusion + Scoped Budget Hierarchy):**
  1. **Exclude `table_grids` spans from row-level B3 extraction (`app/engines/compact_alignment.py` & `entity_extractor.py`):**
     - When a node has validated `node.table_grids` (handled by M8's `table_diff` engine!), `extract_entities(node, parent, exclude_spans=[g.span for g in node.table_grids])` skips characters inside `grid.span`!
     - Non-table prose inside the same owning `ARTICLE` (before/after the table!) STILL runs normal row-level B3 under `b3_entities`!
     - Table cell entities run strictly inside `table_diff.py`, charging **ONLY** `budget.charge("table_cells", ...)` (`max_table_cells = 4_000`) and `budget.charge("table_entities", ...)` (`max_table_entities = 2_048`) — **zero charge** against `b3_entities` or `MAX_B3_ENTITIES_PER_NODE`!
  2. **Scoped Budget & Incomplete-Status Propagation Hierarchy (User §11 — Document → Section/Article → Table → Row):**
     - Each `TableDiffResult` carries explicit `table_status: Literal["COMPLETE", "INCOMPLETE_BUDGET", "REFUSED_IRREGULAR"]`!
     - **Fairness & anti-starvation:** Allocate a per-table soft share `per_table_entity_cap = min(max_table_entities, max(256, max_table_entities // max(1, num_tables)))` so one huge 200-row table cannot starve a second small 5-row table in the same contract!
     - **If Table T exceeds its table budget (`table_cells` or `table_entities`):**
       - Mark ONLY Table T: `table_status = "INCOMPLETE_BUDGET"`, `TABLE_BUDGET_EXCEEDED` + `TABLE_REQUIRES_MANUAL_REVIEW` + `needs_review = True` (`review_priority = "HIGH"` or `"UNASSESSED"` for T's unassessed cells — NEVER claiming `"COMPLETE"` for T!).
       - All OTHER tables within budget and **ALL non-table clauses** (e.g., `30 → 90 ngày`) remain **`COMPLETE`** with full semantic assessment!
       - Top-level `routing_metadata.processing_status` becomes **`"PARTIAL"`** and `routing_metadata.limitations` includes `"TABLE_BUDGET_EXCEEDED"` (honest document-level propagation without destroying valid results!).
  3. **Verification on Claude's `M8-1` Counterexample:** An article holding a 30-row × 3-money-column table + an unrelated `30 → 90 ngày` clause elsewhere: non-table clause is `HIGH`, `DATE_OR_DURATION_CHANGE`, `COMPLETE`; table cells are fully assessed under `table_entities`! Even a 300-row table exceeding `table_entities` leaves the `30 → 90 ngày` clause 100% assessed and `COMPLETE`!

---

## 2. Numeric/Value-Column Exclusion from Business Identity Keys (Resolves `M8-2` MEDIUM)

- **Root cause (`M8-2`):** On `Đơn giá | Hạng mục` with swapped prices, both columns gave `agree = 0` and tie-breaker `-K` picked column 0 (`Đơn giá`), misreporting a price swap as items renamed/moved!
- **Exact Fix (`app/engines/table_diff.py`):**
  1. Exclude from business key selection BOTH:
     - Monotonic ordinal columns (`STT` / `1..R` / `I..R` — `M8-1` rev 1), **AND**
     - **Value / measurement columns** (columns where `>= 50%` of data cells parse as pure numbers, currency `MONEY`, `PERCENTAGE`, or `DATE`/`DURATION`), **UNLESS** the column header explicitly matches a closed identifier header lexeme (`^(?:mã|code|id|sku|số\s*hiệu|mã\s*hàng|mã\s*sp|item\s*code|part\s*no\.?)$`, case-insensitive)!
  2. When all remaining eligible candidate keys tie with `agree == 0` (zero agreement on non-key columns, e.g., pure swap or total rewrite), **refuse key-join** and fall back to non-numeric cell content matching (with positional tie-break), reporting price swaps accurately as `MODIFIED` price cells (`CRITICAL MONEY_CHANGE`) rather than swapped item names!

---

## 3. Full Safety Coverage for Added/Deleted Rows & Columns Inside Any Owning Node (Resolves `M8-3` MEDIUM)

- **Root cause (`M8-3`):** `review_priority.py:42-45` only auto-flagged `node_type == "TABLE"`, leaving an `ADDED`/`DELETED` row inside an in-article `table_grid` unflagged!
- **Exact Fix:**
  1. Whenever ANY `table_grid` (whether owned by `TABLE`, `ARTICLE`, or `CLAUSE`) has:
     - `ADDED` or `DELETED` table rows → extract B3 entities (under `table_entities` budget) on added/deleted row cells AND unconditionally attach `TABLE_REQUIRES_MANUAL_REVIEW` (`review_priority >= "HIGH"`, `needs_review = True`, escalating to `"CRITICAL"` if added/deleted row contains `MONEY`/`PERCENTAGE`/`MODALITY`!).
     - `ADDED_COLUMN` or `DELETED_COLUMN` → attach `TABLE_REQUIRES_MANUAL_REVIEW` (`review_priority >= "HIGH"`, `needs_review = True`).
     - `MODIFIED` cells → run B3 cell entity deltas + **H3a7 conservative `symmetric_unexplained_changes`** (zero `không` compound bypasses, `H6-1`/`H6-2` fixed!).
  2. Emit row moves as `NodeRelation(relation_type="TABLE_ROW_MOVE")` conforming to all 8 `SDM-1` invariants (`dev_table_reorder` -> `MOVE 1/1`).

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_table_diff.py`:**
   - 30-row × 3-money-column in-article table + unrelated `30 → 90 ngày` clause: clause stays `COMPLETE` (`HIGH`, `DATE_OR_DURATION_CHANGE`); 300-row table exceeds only table budget (`table_status="INCOMPLETE_BUDGET"`, `processing_status="PARTIAL"`) while non-table clause STILL stays assessed! (`M8-1`).
   - `Đơn giá | Hạng mục` and `Hạng mục | Đơn giá` with swapped prices both report price edits (`MONEY_CHANGE`), NOT swapped item names (`M8-2`).
   - Added/deleted row with money inside an **in-article** table sets `TABLE_REQUIRES_MANUAL_REVIEW` + `needs_review = True` (`M8-3`).
   - `STT | Mã | SL` reorder, `dev_table_reorder` (`MOVE 1/1`), headerless/duplicate-header/merged-cell refusal, H3a7 conservative cell guard (`bảo đảm trên đường hàng không bị hư hỏng` & `hai triệu tập tài liệu`), frozen M2 `b3-v2` non-regression (`SDM-4`), `tests/test_safety_invariants.py` (`X-1`).
2. Full pytest + frontend XSS/CSP tests + `14/14` compat + `27/27` harness + Gate 6 `APPROVED`.
