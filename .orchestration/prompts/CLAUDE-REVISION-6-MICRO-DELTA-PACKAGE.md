# Claude Code Micro-Delta Revision 6 Spec Re-Challenge Package (2 Specs Only)

## 0. Scope & Locked Approvals (`DEC-INC-APPROVAL-20261201`, `DEC-DELTA-REVIEW-20261201`)
- **DO NOT re-review the 11 LOCKED APPROVED specs (11/11 verified byte-identical in `specs/snapshots/rev6/MANIFEST.json`!):**
  - Rev 3 locked (4): `SEC-F15-2A-hotfix-spec.md` (`c55d2bb3ed8b`), `M6-Phase4-pruning-scalability-spec.md` (`2024aecc737c`), `M9-Phase7-hardening-spec.md` (`e7f55118386e`), `TRACEABILITY-MATRIX.md` (`821945275506`).
  - Rev 4 locked (5): `SEC-F15-2B-pdf-dos-hardening-spec.md` (`e7c052d74c80`, `I-SB-1..3`), `SHARED-DATA-MODEL.md` (`7e3308682434`), `M2-P2a-spec.md` (`e25406e79bf5`), `M4-Phase1-unified-doc-spec.md` (`d1e8d4406abb`), `M5-Phase3-router-spec.md` (`43bd509c3bbd`).
  - **Newly Rev 5 locked (2):** `M3-alignment-correctness-spec.md` (`8308f7398724`, note `N5-1` in `prompts/M3-alignment-correctness.md`), `M7-Phase5-relationship-recovery-spec.md` (`cc72d4ecb1ff`, mandatory condition **`I-M7-1`** + `N5-2`/`N5-3` copied verbatim into `prompts/P5-recovery.md`).
- **Scope:** Verify closure ONLY of your 3 remaining Rev 5 blockers (`R5-M8-1`, `R4-M8-4` remaining overflow floor, `R4-A-1` remaining epistemic tags) across the **2 modified Revision 6 files** below!
- **STRICT WRITE BOUNDARY:** Do NOT edit any source, test, spec, or git state. Write **ONLY** `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\REV6-micro-delta-claude.md`.

## 1. Exact Revision 6 Micro-Delta Files & SHA-256 Hashes (Archived in `specs/snapshots/rev6/`)
| File | SHA-256 (12) | Lines | Specific Findings Closed |
|---|---|---|---|
| `specs/REVISION-6-FINDING-LEDGER.md` | `14483ca902a4` | 14 | Complete Rev 6 audit ledger |
| `specs/M8-Phase6-table-diff-spec.md` | `0b4b4576a13b` | 142 | `R5-M8-1`, `R4-M8-4` (+ `N5-4` disclosure) |
| `specs/ALGORITHM-RESEARCH.md` | `cb9fb190d5fd` | 268 | `R4-A-1` (`11 × 17 = 187` axes preserved) |

## 2. Focused Verification Checklist
1. **`R5-M8-1` (`M8`):** Confirm grid-span exclusion changes ONLY which budget (`table_entities` vs global `b3_entities`) is charged, while §2.3(3e) runs existing whole-line B3 + H3a8 on every changed/added/deleted grid line (Cases C & D: TAB `2.000.000\tđồng` → `CRITICAL`, `30\tngày` → `HIGH`) and §2.3(3f) retains cross-reference & ambiguity detection on EVERY grid line, changed or unchanged (Cases A & B: unchanged `theo Điều 2` on renumbered target → `UNCHANGED HIGH` + `INTERNAL_CROSS_REFERENCE_RISK`; unchanged `theo khoản nêu trên` → `>= HIGH` + `UNRESOLVED_CROSS_REFERENCE` + `AMBIGUOUS_ENTITY`), and §4 mandates Cases A–D tests!
2. **`R4-M8-4` (`M8`):** Confirm §3.1 sets `review_priority = "CRITICAL"`, `"CRITICAL_PRIORITY_CHANGE"`, `"TABLE_BUDGET_EXCEEDED"`, `"TABLE_REQUIRES_MANUAL_REVIEW"`, `needs_review = True` on BOTH `TableDiffResult` and owning `AlignedPair` whenever ANY changed/added/deleted table material or cross-ref scan overflows `table_cells` or `table_entities` (`table_status == "INCOMPLETE_BUDGET"`), and §4 mandates the 300-row 4-modified-date-col + 1-added-money-row overflow test returning `CRITICAL`!
3. **`R4-A-1` (`ALGORITHM-RESEARCH`):** Confirm Alg 8 (9) is retagged `[Design assumption]` (with `I-M7-1`), Alg 9 (3) & (9) say `"to be verified by M8 tests"` and align with Rev 6 M8 (`R5-M8-1`, `R4-M8-4`, `N5-4`), and exact `11 × 17 = 187` numbered axes are intact.
4. *(Quick check)* Confirm `I-M7-1` was faithfully propagated into `prompts/P5-recovery.md`.

## 3. Required Output (`.orchestration/reviews/REV6-micro-delta-claude.md`)
1. Per-document verdict table for the 2 Rev 6 specs (`APPROVED` / `CHANGES_REQUIRED`).
2. Closure table for `R5-M8-1`, `R4-M8-4`, `R4-A-1`.
3. End with exact sentinel line: `AEDD-DONE`
