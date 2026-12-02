# Claude Code Focused Revision 4 Spec Delta Re-Challenge Package

## 0. Scope, Incremental Approvals & Focused Delta Convergence Policy
- **Governing Policies:** **`DEC-INC-APPROVAL-20261201`**, **`DEC-RISK-PRESERVATION-20261201`** (Invariant **S8**), and **`DEC-DELTA-REVIEW-20261201`** (User Directive §§1, 3, 4, 14).
- **DO NOT re-review LOCKED APPROVED Revision 3 specs (100% byte-identical to Rev 3 snapshot):**
  - `specs/SEC-F15-2A-hotfix-spec.md` (`c55d2bb3ed8b`) — **LOCKED APPROVED** (already implemented in isolated worktree for Codex Gate 6!)
  - `specs/M6-Phase4-pruning-scalability-spec.md` (`2024aecc737c`) — **LOCKED APPROVED**
  - `specs/M9-Phase7-hardening-spec.md` (`e7f55118386e`) — **LOCKED APPROVED**
  - `specs/TRACEABILITY-MATRIX.md` (`821945275506`) — **LOCKED APPROVED**
- **DO NOT review H3a8 or SEC-F15.2-A code:** OpenAI Codex independently performs Gate 6 code review of both in `prompts/CODEX-H3a8-AND-SEC15A-REVIEW-PACKAGE.md`.
- **DO NOT reopen CLOSED findings** from Package #02 or Rev 3 (`SEC-1`, `SEC-3`, `SEC-4`, `SDM-1`, `SDM-2`, `SDM-4`, `M2-1`, `M2-3`, `M3-1` 0/60,000, `M3-3`, `M3-4`, `M4-1..3`, `M5-2`, `M6-1..2`, `M7-3`, `M8-2..3`, `M9-1..4`, `X-1`, `X-2`, `T-1`) unless you discover a newly introduced contradiction in Revision 4!
- **STRICT WRITE BOUNDARY:**
  - **DO NOT** edit any source, test, frontend, or spec file.
  - Write **ONLY** one file: `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\REV4-delta-challenge-claude.md`.
  - **DO NOT** run `git commit` or touch `C:\Users\Admin\contract-diff`.

---

## 1. Exact Revision 4 Delta Documents & SHA-256 Hashes to Review

Start with `.orchestration/specs/REVISION-4-FINDING-LEDGER.md` (`39b373653556`). Historical verbatim snapshots have been recovered and archived in `.orchestration/specs/snapshots/{rev1,rev2,rev3,rev4}/` with `MANIFEST.json` — ZERO specification data loss!

| Document (Revision 4) | SHA-256 (12) | Lines | Specific Rev 3 Blockers Addressed |
|---|---|---|---|
| `specs/REVISION-4-FINDING-LEDGER.md` | `39b373653556` | 32 | Complete Rev 4 audit trail |
| `specs/SHARED-DATA-MODEL.md` | `7e3308682434` | 378 | `SDM-3`, `M2-2`, `R3-X1`, `R3-X2` (Invariant S8), `N-SDM-1` |
| `specs/SEC-F15-2B-pdf-dos-hardening-spec.md` | `e7c052d74c80` | 85 | `R3-SB-1`, `R3-SB-2`, `R3-SB-3`, `N-B1..3`, single HTTP 422 contract |
| `specs/M2-P2a-spec.md` | `e25406e79bf5` | 100 | `M2-2`, `SDM-3`, self-contained restoration |
| `specs/M3-alignment-correctness-spec.md` | `0636c12116bf` | 131 | `M3-2` (S8 priority monotonicity + enumerated stopwords), `R3-X1`, `N-M3-1`, `N-M3-2` |
| `specs/M4-Phase1-unified-doc-spec.md` | `d1e8d4406abb` | 96 | `R3-X1` (full Rev 2 restored), `N-M4-1` (`Q.` abbrev), `N-M4-2` |
| `specs/M5-Phase3-router-spec.md` | `43bd509c3bbd` | 66 | `M5-1` (`CERTIFIED_SHORTCUT` exact-anchor precondition), `R3-X1` (`RoutingMetadata` in SHARED) |
| `specs/M7-Phase5-relationship-recovery-spec.md` | `b49b9a0bfffc` | 100 | `M7-1` (common-run residue + S8), `M7-2`/`SDM-3`, `R3-X1` (full Rev 2 restored), `N-M7-1` |
| `specs/M8-Phase6-table-diff-spec.md` | `c2cd94647e7a` | 112 | `R3-M8-1` (S8 row propagation + conditional `exclude_spans`), `M8-1` (table-aware local diff), `R3-X1` |
| `specs/ALGORITHM-RESEARCH.md` | `e6b9974257e6` | 268 | `A-1` (all `11 × 17 = 187` individual axes restored, Alg 3 & Alg 7 fixed) |

---

## 2. Focused Delta Verification Checklist (Strictly Scoped to Your Rev 3 Blockers)

Verify each blocker closure directly and report any concrete remaining contradiction or counterexample:

1. **`SDM-3` + `M2-2` + `R3-X1` + `R3-X2` (`SHARED-DATA-MODEL.md` & `M2`):**
   - Verify the Rev 4 §1.3 truth table resolves BOTH `M2-2` (`UNCHANGED` + `LABEL_CHANGED` + `LabelChange(ADDED|DELETED)` for one-sided `None` $\kappa$) AND `SDM-3` (`ADDED`/`DELETED` legally carrying `SPLIT`/`MERGED`/`RESTRUCTURED` matching `row.relation_ids` — zero rejection on normal `ONE_TO_MANY_SPLIT`, `MANY_TO_ONE_MERGE`, `MANY_TO_MANY_RESTRUCTURE`!).
   - Verify ALL missing types from `R3-X1` (`LayoutBBox`, `TableGrid*`, `RouteClass`, `RoutingDecision`, `RoutingMetadata`, `TableDiffResult`/`TableRowDiff`/`TableCellDiff`/`TableColumnMapping`, `cross_type_match`, `new_node_type`, `table_diffs`, `evidence_basis`) are defined cleanly with zero field conflicts.
   - Verify Invariant **S8** (`DEC-RISK-PRESERVATION-20261201`) in §3 separates baseline risk / confidence / confirmed risk / uncertainty / review warning without turning into unconditional severity inflation.
   - Verify `N-SDM-1` (empty table cell `start == end`, dict validation inside `serialize_structured_response`).
2. **`R3-SB-1` + `R3-SB-2` + `R3-SB-3` (`SEC-F15-2B-pdf-dos-hardening-spec.md`):**
   - Confirm `/Subtype /Image` XObjects are strictly skipped by Layer B (`R3-SB-1` 8-page A4 grayscale PDF passes HTTP 200!).
   - Confirm Layer A (OS Job Object with `ready_event` startup handshake + `argtypes`/`restype` on Windows; `RLIMIT_AS` + RSS watchdog on POSIX; single unambiguous calibration formula over full structured 500k job) is cleanly stated as the true security guarantee wrapping `count_pdf_pages()` through comparison, with `/XRef`, `/ObjStm`, and `bfrange` CMap loads honestly listed as Layer A residuals (`R3-SB-2`, `N-B1..3`).
   - Confirm `_BudgetedPageInterpreter` counts EVERY operator + `Do` recursion depth/calls + deadline inside `PDFPageInterpreter.execute()` (`R3-SB-3`), and ONE unified HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED` contract is defined (504 for timeout, 500 for non-OOM crash).
3. **`M3-2` + `R3-X1` (`M3-alignment-correctness-spec.md`):**
   - Confirm S8 enforces `review_priority >= max(classify(DEL u), classify(ADD v))` + `AMBIGUOUS_CLAUSE_ALIGNMENT` + `needs_review=True` on EVERY gate-admitted pair (`lex < tau_orphan`), closing both `"Công ty Minh Long"` (`HIGH`) and equal-amount (`CRITICAL`) counterexamples!
   - Confirm `_VI_LEGAL_STOPWORDS` and `_VI_LEGAL_SCAFFOLD_PHRASES` are enumerated verbatim, party-name & `N-M3-2` additive limitations are disclosed, `F-08` abbreviations are case-insensitive (`N-M3-1`), and full F-19/F-22/F-03A/F-03C/F-10 text is restored cleanly.
4. **`R3-X1` + `N-M4-1..2` (`M4-Phase1-unified-doc-spec.md`):**
   - Confirm full Rev 2 `P1-NOSPACE` grammar, `PIPE`/`TAB`/`PDF_GEOMETRY` grid rules, and refusal thresholds are restored verbatim; verify `N-M4-1` excludes `_VI_ABBREVIATIONS` from Rule 2 `". "` split (`Q. Bình Thạnh` stays intact).
5. **`M5-1` (`M5-Phase3-router-spec.md`):**
   - Confirm tightened `CERTIFIED_SHORTCUT` precondition (`>= 20`-char unique case-insensitive `EXACT_ANCHOR` or explicit case-insensitive duplicate group; else falls through to `FULL_STRUCTURED`) closes the `1. Bản gốc / 2. BẢN GỐC / 3. Bản Gốc` counterexample cleanly!
6. **`M7-1` + `M7-2` + `R3-X1` (`M7-Phase5-relationship-recovery-spec.md`):**
   - Confirm full Rev 2 candidate gen, component signal definitions (`s_body`, `s_sub`, `c_m`, `rho_ov`, `s_head`, `s_parent`, `s_nbr=0.0`, `s_ord`), unambiguous two-branch $S(L, R)$, and deterministic set packing are restored verbatim.
   - Confirm longest-common-run residue check + S8 (`>= P_base` + `needs_review=True` on heuristic relations) + Rev 4 schema-valid `SPLIT`/`MERGED`/`RESTRUCTURED` markers + positional 1-to-1 verbatim entity matching (`N-M7-1`, always keeping `needs_review=True`) close `M7-1` and `M7-2`.
7. **`R3-M8-1` + `M8-1` + `R3-X1` (`M8-Phase6-table-diff-spec.md`):**
   - Confirm owning-row `max` priority & warning propagation + conditional `exclude_spans` (`table_status == "COMPLETE"` ONLY; `REFUSED_IRREGULAR` stays in row B3!) closes `R3-M8-1` (changed prices stay `CRITICAL`!).
   - Confirm **Table-Aware Local Diff Projection** (§3.2) keeps 100-row & 300-row structured tables feasible under `MAX_DIFF_PAIR_WORK = 2,000,000` while satisfying `validate_edits()` (and verify exact 30-row & 300-row cell/entity math in §4!).
   - Confirm full Rev 2 table alignment algorithm is restored verbatim.
8. **`A-1` (`ALGORITHM-RESEARCH.md`):**
   - Confirm ALL 11 algorithms contain ALL 17 numbered axes `(1)`–`(17)` individually with honest epistemic tags (`[Proven]`/`[Measured]`/`[Design assumption]`/`[Heuristic]`), and that Algorithm 3 and Algorithm 7 statements match Rev 4 specs accurately.

---

## 3. Required Output Format (`.orchestration/reviews/REV4-delta-challenge-claude.md`)
Write `.orchestration/reviews/REV4-delta-challenge-claude.md` containing:
1. **Per-Document Verdict Table** for the 9 Revision 4 specs (`SEC-F15.2-B`, `SHARED-DATA-MODEL`, `M2`, `M3`, `M4`, `M5`, `M7`, `M8`, `ALGORITHM-RESEARCH`) — each marked **`APPROVED`** or **`CHANGES_REQUIRED`** (acknowledging the 4 locked Rev 3 approvals remain untouched!).
2. **Rev 3 Finding Closure Table (`R3-SB-1..3`, `SDM-3`, `M2-2`, `M3-2`, `M5-1`, `M7-1..2`, `M8-1`, `R3-M8-1`, `R3-X1..2`, `A-1`):** Marked **`CLOSED`** or **`REMAINING`** with concrete counterexample.
3. **Any New Blocking / Non-Blocking Findings** (per `DEC-DELTA-REVIEW-20261201`: log non-blocking improvements to backlog without blocking approval if release contract is satisfied).
4. End with the exact sentinel line: `AEDD-DONE`
