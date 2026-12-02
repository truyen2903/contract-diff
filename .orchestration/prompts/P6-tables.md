# Implementation Task Package — P6-TABLES (M8, LOCKED APPROVED Rev 6 + Mandatory Condition `I-M8-1`)

- **Spec (read verbatim — LOCKED APPROVED Rev 6):** `.orchestration/specs/M8-Phase6-table-diff-spec.md` (`0b4b4576a13b`)
- **Approval Record:** `.orchestration/reviews/REV6-micro-delta-claude.md` (`APPROVED` with mandatory implementation condition **`I-M8-1`** and notes `N6-1..6`)
- **Shared Contract:** `.orchestration/specs/SHARED-DATA-MODEL.md` (LOCKED Rev 4, `7e3308682434`)
- **Precondition:** `M7` (`P5-RECOVERY`, LOCKED Rev 5 `cc72d4ecb1ff` + `I-M7-1`) committed & Gate 6 `APPROVED` (strict sequential gate `X-2`). **Design approval is NOT code approval.**
- **Workspace:** `C:\Users\Admin\contract-diff-aedd` (`aedd/integration`). Never touch `C:\Users\Admin\contract-diff` or `output/`.
- **Allowed Write Scope:** `app/core/config.py`, `app/engines/{alignment_budget,entity_extractor,table_diff,diff_router,compact_alignment}.py`, `app/schemas/alignment.py`, `tests/test_table_diff.py`, `frontend/src/{types,evidence,report,report.test}.ts`, `frontend/src/components/DiffPane.tsx`.

## Key Requirements (LOCKED Rev 6 + Mandatory Condition `I-M8-1`)
1. **Header Detection, Duplicate-Safe Columns & Ordinal+Value Key Exclusion (`M8-2`):** Conservative refusal (`REFUSED_IRREGULAR`, NEVER excluded from row B3!); 3-rule header detection; duplicate-safe 3-pass columns; exclude ordinal AND non-identifier value columns; refuse `agree == 0` ties; Fenwick LIS `TABLE_ROW_MOVE` (`dev_table_reorder` `MOVE 1/1`).
2. **Complete Priority-First Cell, Whole-Line & Cross-Ref Evaluation (`R4-M8-1`, `R4-M8-2`, `R4-M8-4`, `R5-M8-1`):**
   - `table_entities` (`MAX_TABLE_ENTITIES_TOTAL = 2_048`, per-table fair share) charges ONLY extracted entities in steps (a)–(f) (unchanged lines without cross-refs/ambiguities charge `0`!): (a) changed header cells (`Giá sau giảm 5% → 15%` → `CRITICAL`), (b) all cells of `ADDED`/`DELETED` columns (`Đơn giá` deletion → `CRITICAL`), (c) `MODIFIED` data cells (B3 + H3a8 cell guard), (d) `ADDED`/`DELETED` data rows (`M8-3`), **(e) whole-line B3 + H3a8 floor on every changed/added/deleted grid line** (`2.000.000\tđồng` → `CRITICAL`, `30\tngày` → `HIGH`), **(f) cross-reference & ambiguity retention on EVERY grid line, changed or unchanged** (unchanged `theo Điều 2` on renumbered target → `UNCHANGED HIGH` + `INTERNAL_CROSS_REFERENCE_RISK`; unchanged `theo khoản nêu trên` → `>= HIGH` + `UNRESOLVED_CROSS_REFERENCE` + `AMBIGUOUS_ENTITY`).
   - **Mandatory Hierarchical Warning & Review Aggregation (`R4-M8-2`):** Propagate union of `warnings` and `needs_review = bool(warnings)` strictly from `TableCellDiff` + whole-line + cross-ref → `TableRowDiff` → `TableDiffResult` → owning `AlignedPair` (`được từ chối → phải từ chối` returns HTTP 200 `CRITICAL` + `needs_review = True`!).
3. **Whitespace-Token Safe Local Diff Projection (`M8-1`, `R4-M8-3`, `N4-6`):** Keep exact cell spans in `TableCellDiff`; project `row.word_changes` via per-row whitespace-token `diff_words(old_row_line, new_row_line)` shifted by row line start (passes `validate_edits()` on no-space PIPE `M2|2.000.000|kg`, spaced PIPE, TAB, and PDF-geometry tables without raising `MAX_DIFF_PAIR_WORK`!). Gap fallback emits `DIFF_SEGMENT_APPROXIMATED` (`N4-6`).
4. **Budget-Only Exclusion & Unconditional `CRITICAL` Overflow Floor (`R4-M8-4`, `R5-M8-1`):** Exclude `table_status == "COMPLETE"` spans from row B3 ONLY after §2.3 steps (a)–(f) complete; whenever ANY changed/added/deleted material or cross-ref scan overflows `table_cells` or `table_entities` (`table_status == "INCOMPLETE_BUDGET"`), set **`review_priority = "CRITICAL"`** + `"CRITICAL_PRIORITY_CHANGE"` + `"TABLE_BUDGET_EXCEEDED"` + `"TABLE_REQUIRES_MANUAL_REVIEW"` + `needs_review = True` on BOTH table and owning row while non-table `30 → 90 ngày` stays `COMPLETE HIGH`!

## MANDATORY IMPLEMENTATION CONDITION `I-M8-1` (Copied Verbatim from `reviews/REV6-micro-delta-claude.md` §3 — Required for M8 Approval!)

### Part 1: define "changed grid line" by line text.
- §2.3(e) lists "`MODIFIED` data row line". A row whose aligned cells are identical but whose line lost or gained a column could be read as `UNCHANGED` and skipped. §3.2 already defines a modified line as `old_row_line != new_row_line`, and the change log says every changed grid line, so this is a clarification.
- **Condition:** apply §2.3(e) to every matched line pair whose text differs, whatever `TableRowDiff.status` is, including lines changed only because a column was added, deleted or moved.
- **Why mandatory:** per-column evaluation of a deleted currency column yields no entity (VERIFIED for `đồng` and its header), so under the status reading Case E gives `HIGH` instead of `CRITICAL` (DERIVED).
- **Required Regression Test (`I-M8-1` Part 1 / Case E):** TAB table `Hạng mục / Đơn giá / Tiền tệ`; delete `Tiền tệ`; the owning row MUST be **`CRITICAL`**!

### Part 2: extraction limit errors inside table diff are unassessed material.
- VERIFIED: a line with 17 money values per side raises `AlignmentResultTooLargeError` (`B3 entity pairing limit exceeded`, 256 candidates); 16 passes. §3.1 covers only `table_cells` and `table_entities` overflow.
- **Condition:** catch the per-cell and per-line limits (64 entities, 256 pair candidates) inside `table_diff`, and treat that material as unassessed: `INCOMPLETE_BUDGET` with the §3.1 `CRITICAL` floor. The error must not become an HTTP error or blank non-table clauses.
- **Required Regression Test (`I-M8-1` Part 2):** one changed row with 17 money columns plus an unrelated `30 → 90 ngày` clause: table MUST be **`INCOMPLETE_BUDGET` + `CRITICAL`** (`CRITICAL_PRIORITY_CHANGE`, `TABLE_BUDGET_EXCEEDED`, `TABLE_REQUIRES_MANUAL_REVIEW`, `needs_review = True`), and the unrelated `30 → 90 ngày` clause MUST stay **`COMPLETE HIGH`**!

## Implementation Notes from `reviews/REV6-micro-delta-claude.md` §4 (`N6-1..6`)
- **`N6-1` (recommended):** Union whole-line `semantic_signals` into the owning row (and shift offsets into `own_text` if storing whole-line entities) so Cases C and D preserve signal types alongside priority & warnings.
- **`N6-2`:** Pass `node_type="CLAUSE"` (NOT `"ARTICLE"`) to `classify_pair` on added/deleted table lines so added lines match step (d) (`HIGH`, escalating to `CRITICAL` on `MONEY`/`PERCENTAGE`/`MODALITY`).
- **`N6-3`:** In the 30-row 3-money-col test, whole-line extraction yields `6` entities + `2` cell entities (`<= 2,048`); assert `<= 2,048`, NOT exact count `4`.
- **`N6-4..6`:** Documented boundaries preserved (overflow cross-ref scan conservatively `CRITICAL`; overflow replaces partial warning set with overflow set + `CRITICAL` + review; heuristic row matching governed by SHARED §3 M8 matrix).

## Verification
All Rev 6 §4 tests (Cases A–D `R5-M8-1`, **Case E `I-M8-1` Part 1 deleted `Tiền tệ` TAB column → `CRITICAL`**, **`I-M8-1` Part 2 17-money-column row + unrelated `30 → 90 ngày` → table `INCOMPLETE_BUDGET CRITICAL` & clause `COMPLETE HIGH`**, deleted `Đơn giá` col, header `%` edit, modality-only cell HTTP 200, no-space PIPE/TAB/PDF `validate_edits()`, 30-row, 300-row single-edit `COMPLETE CRITICAL`, 300-row 4-date-col + added-money-row overflow `INCOMPLETE_BUDGET CRITICAL`, 450-row cell overflow `INCOMPLETE_BUDGET CRITICAL`, `REFUSED_IRREGULAR` price edit, `dev_table_reorder`), frontend `evidence.ts`/`report.ts`, `tests/test_safety_invariants.py`, full pytest, `14/14` compat, harness. Do NOT commit or push without Gate 6.
