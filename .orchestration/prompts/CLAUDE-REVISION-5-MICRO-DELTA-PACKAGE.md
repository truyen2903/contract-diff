# Claude Code Micro-Delta Revision 5 Spec Re-Challenge Package (4 Specs Only)

## 0. Scope & Locked Approvals (`DEC-INC-APPROVAL-20261201`, `DEC-DELTA-REVIEW-20261201`)
- **DO NOT re-review the 9 LOCKED APPROVED specs (9/9 verified byte-identical!):**
  - Rev 3 locked (4): `SEC-F15-2A-hotfix-spec.md` (`c55d2bb3ed8b`), `M6-Phase4-pruning-scalability-spec.md` (`2024aecc737c`), `M9-Phase7-hardening-spec.md` (`e7f55118386e`), `TRACEABILITY-MATRIX.md` (`821945275506`).
  - Rev 4 locked (5): `SEC-F15-2B-pdf-dos-hardening-spec.md` (`e7c052d74c80` — mandatory conditions `I-SB-1..3` propagated verbatim into `prompts/SEC-F15-2B-pdf-dos-hardening.md`), `SHARED-DATA-MODEL.md` (`7e3308682434`), `M2-P2a-spec.md` (`e25406e79bf5`), `M4-Phase1-unified-doc-spec.md` (`d1e8d4406abb`), `M5-Phase3-router-spec.md` (`43bd509c3bbd`).
- **Scope:** Verify closure ONLY of your 8 Rev 4 findings (`R4-M3-1`, `R4-M7-1`, `R4-M7-2`, `R4-M8-1..4`, `R4-A-1`) across the **4 modified Revision 5 specs** below!
- **STRICT WRITE BOUNDARY:** Do NOT edit any source, test, spec, or git state. Write **ONLY** `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\REV5-micro-delta-claude.md`.

## 1. Exact Revision 5 Micro-Delta Files & SHA-256 Hashes (Archived in `specs/snapshots/rev5/`)
| File | SHA-256 (12) | Lines | Specific Rev 4 Findings Closed |
|---|---|---|---|
| `specs/REVISION-5-FINDING-LEDGER.md` | `22e7323966a1` | 20 | Complete Rev 5 audit ledger |
| `specs/M3-alignment-correctness-spec.md` | `8308f7398724` | 139 | `R4-M3-1` (+ `N4-7` disclosure) |
| `specs/M7-Phase5-relationship-recovery-spec.md` | `cc72d4ecb1ff` | 105 | `R4-M7-1`, `R4-M7-2` (+ `N4-2`) |
| `specs/M8-Phase6-table-diff-spec.md` | `db1552fd80bf` | 131 | `R4-M8-1`, `R4-M8-2`, `R4-M8-3`, `R4-M8-4` (+ `N4-6`) |
| `specs/ALGORITHM-RESEARCH.md` | `76948ed23ff8` | 268 | `R4-A-1`, `N4-8` (`11 × 17 = 187` axes preserved) |

## 2. Focused Verification Checklist
1. **`R4-M3-1` (`M3`):** Confirm `P_base(u, v)` calls exact production unpaired `pair_entities(old_e, [], del_op)` / `pair_entities([], new_e, add_op)` into `classify_pair`, worked example states `CRITICAL` for `"Công ty Minh Long ... bảo mật ..."`, and §5 tests `paired.review_priority >= max(unpaired_del, unpaired_add)` on a multi-clause corpus where the gate admits the pair.
2. **`R4-M7-1` & `R4-M7-2` (`M7`):** Confirm §3 rule 5 (`MEDIUM`, `VERBATIM_POSITIONAL_SPLIT_MATCH`, `needs_review=True`) applies strictly when every residual opcode is label/numbering/whitespace/punctuation ONLY (zero lexical words added/deleted/replaced!), so both exception splits (`trừ lỗi bên thuê`, `trừ trường hợp bất khả kháng`) keep `>= max(P_sem, P_base)` (`>= HIGH`); confirm §4 shared-suffix expectation accepts either rejection or S8-safe `>= P_base` + `needs_review=True`.
3. **`R4-M8-1..4` (`M8`):**
   - `R4-M8-1`: Changed header cells (`Giá sau giảm 5% → 15%`) and all cells of `ADDED`/`DELETED` columns (`Đơn giá`) run full B3 + `pair_entities` + `classify_pair` + H3a8 (`CRITICAL`!); `exclude_spans` only covers completely evaluated grids.
   - `R4-M8-2`: Hierarchical `warnings` & `needs_review = bool(warnings)` propagation `cell → row → table (incl. headers/columns) → AlignedPair` (`được từ chối → phải từ chối` returns HTTP 200 `CRITICAL` + `needs_review=True`).
   - `R4-M8-3`: Per-row whitespace-token `diff_words(old_row_line, new_row_line)` shifted by row start satisfies `validate_edits()` on no-space PIPE (`M2|2.000.000|kg`), spaced PIPE, TAB, and PDF-geometry tables (exact cell spans retained in `TableCellDiff`).
   - `R4-M8-4`: `table_entities` charges ONLY evaluated changed/added/deleted cells in priority-first order (plus diff-line B3 on `table_cells` overflow), matching §4 tests cleanly (300-row single-edit `COMPLETE CRITICAL`, 300-row 4-money-col entity overflow `INCOMPLETE_BUDGET CRITICAL`, 450-row cell overflow `INCOMPLETE_BUDGET CRITICAL`, non-table `30 → 90 ngày` `COMPLETE HIGH`).
4. **`R4-A-1` & `N4-8` (`ALGORITHM-RESEARCH`):** Confirm Algorithms 7, 8, 9, and 11 match Rev 5 / locked M9 accurately with honest epistemic tags and `11 × 17 = 187` axes intact.

## 3. Required Output (`.orchestration/reviews/REV5-micro-delta-claude.md`)
1. Per-document verdict table for the 4 Rev 5 specs (`APPROVED` / `CHANGES_REQUIRED`).
2. Closure table for `R4-M3-1`, `R4-M7-1`, `R4-M7-2`, `R4-M8-1..4`, `R4-A-1`.
3. End with exact sentinel line: `AEDD-DONE`
