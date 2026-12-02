# CLAUDE CODE — MASTER REVIEW & DESIGN RE-CHALLENGE PACKAGE #02 (MODE B HANDOFF)

- **Role:** Independent Architect, Security Auditor & Reviewer (**Claude Code**)
- **Orchestrator:** Antigravity (Master Orchestrator)
- **Workspace:** `C:\Users\Admin\contract-diff-aedd` (branch `aedd/integration`, HEAD `4cb6259` + uncommitted `H3a6`)
- **Demo Workspace (DO NOT TOUCH):** `C:\Users\Admin\contract-diff` (frozen pilot `output/` must remain untouched; never read or tune on `output/`)
- **Python Environment:** `C:\Users\Admin\contract-diff\.venv\Scripts\python.exe`
- **Allowed Write Scope (STRICTLY READ-ONLY ON ALL PRODUCT/TEST/FRONTEND FILES!):**
  You may write **ONLY** these two review output files:
  1. `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\H3a6-R-claude.md`
  2. `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\M2-M9-rechallenge-claude.md`
  Do **NOT** modify any `app/`, `tests/`, `frontend/`, `experiments/`, or `.orchestration/specs/` file. Do **NOT** stage, commit, push, reset, or touch `C:\Users\Admin\contract-diff`.

---

## Context & Governing Decisions Since Package #01

Thank you for the rigorous Package #01 reviews (`reviews/H3a5-R-claude.md` and `reviews/M2-M9-design-challenge-claude.md`). Every critical/high finding has been resolved:
1. **Owner Executive Decisions Recorded in `.orchestration/decisions.md`:**
   - **`DEC-F02-20261201`:** Heavily edited same-parent clauses with sufficient multi-dimensional evidence MUST align as `MODIFIED`/`MOVED_AND_MODIFIED` rather than `DELETED`+`ADDED`; do NOT mechanically lower global thresholds or rely on structure alone; evaluate content, context, structure, subject/obligation correspondence, and competition margin, falling back conservatively when evidence is insufficient. Updating directly contradictory legacy tests (`test_weak_local_edge_is_not_resurrected_below_orphan_threshold`, `test_orphan_component_overflow_and_local_fallback`, `test_assignment.py` / `reference_labels.py` L1 oracle) is explicitly authorized; unrelated tests stay untouched.
   - **`SEC-F15.2`:** Split early P0 streaming PDF `MAX_TEXT_CHARS` hotfix onto its own isolated task & commit immediately after H3a6 Gate 6, ahead of M2.
   - **Approved H3a Business Rule:** `30 → 90 ngày` remains `HIGH` with `needs_review=True`; `change_guard` NEVER raises `review_priority` or alters `semantic_signals`; `needs_review == bool(warnings)`; `priority_rules_version == "b3-priority-v2"`.
2. **H3a6 Implemented & Locally Verified (by Antigravity — awaiting your Gate 6 independent review):**
   - `app/engines/change_guard.py`: 3-gate contextual Vietnamese nominal-compound disambiguation (`A-B1`), extended sign delimiters + glued/spaced signs + accounting `(digits)` (`A-N1`), contrasting ambiguous number words (`A-N2`), one-sided negation/modal scope modifiers (`A-N4`), blank-line-with-spaces `_adjacent` fix + accurate `len(spelled) <= 24` comment (`A-N10`), `thống nhất`/`tỷ lệ`/`triệu tập` numeric compounds + `thứ`/`quý` guard on `tư bản`.
   - `tests/test_change_guard.py`: 56 new tests (`278` total passed).
   - `frontend/src/semanticStage.ts` & `semanticStage.test.tsx`: Vietnamese labels for all 40 backend warning/review_reason codes (`A-N8`).
   - `frontend/src/report.ts` & `report.test.ts`: `escapeHtml(String(entry.page))` + XSS test (`A-N9`).
   - `.orchestration/repro/fuzz_change_guard.py` -> `.orchestration/runs/fuzz-h3a6-report.json`: committed reproducible 5,000+500 fuzz, Mode A vs Mode B symmetry (`0` Mode A, `93` Mode B `SequenceMatcher` classified), and 5-point linear scaling (`5k..100k` across 3 shapes) (`A-N6`).
   - Full local gates run: `1298` backend pytest (`86.05s`), `27` frontend Vitest + `tsc` + `oxlint` + `vite build`, `14/14` Phase A compat vs `4cb6259`, `27/27` harness deterministic (`runs/after-h3a6-verify.json`, 0 non-perf quality diffs vs H3a5), HTTP E2E verified on A-B1/A-N1/A-N2/A-N4 + real PDF fixtures, pilot `output/` untouched.
3. **All Specs & Architecture Contracts Revised (Revision 2):**
   - New: `.orchestration/specs/SEC-F15-2-pdf-hotfix-spec.md`, `.orchestration/specs/SHARED-DATA-MODEL.md`
   - Revised: `.orchestration/specs/M2-P2a-spec.md` through `M9-Phase7-hardening-spec.md`, `TRACEABILITY-MATRIX.md`, `ALGORITHM-RESEARCH.md` (all 10 algorithms individually on all 17 axes), `architecture.md`, `known-issues.md`, `task-board.json`, `quality-gates.json`.

---

## PART A — Focused Independent Gate 6 Re-Review of H3a6

Write your complete review to:
**`C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\H3a6-R-claude.md`**

### Required Checks for Part A
1. **Verify `A-B1` Closure (Adversarial & End-to-End):**
   - Inspect `app/engines/change_guard.py` 3-gate contextual disambiguator (`_has_modal_tail`, `_is_nominal_khong_compound`, `_NUMERIC_COMPOUNDS`).
   - Verify EVERY counterexample from `H3a5-R-claude.md` §2 in both directions AND probe for new bypasses / false-negatives / false-positives around Vietnamese commercial phrases (`hàng không`, `không gian`, `không khí`, `chân không`, `tư bản`, `thứ tư`, `thống nhất`, `tỷ lệ`, NFD, astral Unicode).
2. **Verify `A-N1`, `A-N2`, `A-N4`, `A-N6`, `A-N8`, `A-N9`, `A-N10`:**
   - Check sign delimiters, glued `+-−–±`, spaced `+-−±` (and quiet list en-dash `–`), accounting negatives `(5.000)` vs parenthetical numbers (`ba mươi (30) ngày` or inline references — probe for false alarms!).
   - Check contrasting ambiguous number words (`năm hồ sơ ↔ một hồ sơ`, quiet `một bên → mỗi bên`).
   - Check one-sided scope modifiers after negation/modal tail (`không chỉ`, `không nhất thiết`, `không bao giờ`, `không có quyền đơn phương`, quiet distant inserts & quiet predicate replacements).
   - Verify `fuzz_change_guard.py` and `runs/fuzz-h3a6-report.json` reproduce cleanly; verify `changes.visits == 4 * count` and linear behavior.
   - Check `frontend/src/semanticStage.ts` (all backend warning/reason codes labelled) and `frontend/src/report.ts` (`escapeHtml(String(entry.page))`).
   - Confirm `A-N3`, `A-N5`, `A-N7` are documented honestly in `.orchestration/known-issues.md` without overclaiming.
3. **Independent Verification Execution:**
   - Run `pytest -q -p no:cacheprovider tests/test_change_guard.py` (with temp root outside repo), spot-check or run full pytest, frontend scratch tests/typecheck/lint/build, `fuzz_change_guard.py`, HTTP E2E probe on `khách hàng không được hủy đơn → ... không phải hủy đơn`, and verify `git -C C:\Users\Admin\contract-diff diff 6dd3d8c -- output` is empty.
4. **Verdict Format (Line 3 of `H3a6-R-claude.md`):**
   - `VERDICT: APPROVED` (clears Gate 6 for clean commit & fast-forward to `phase-a-hardening`) OR `VERDICT: CHANGES_REQUIRED` (with exact minimal blocking counterexamples).
   - Label every check explicitly as `VERIFIED`, `DERIVED`, or `NOT_VERIFIED`.

---

## PART B — Design Review of `SEC-F15.2`, `SHARED-DATA-MODEL.md`, and Revised M2–M9 Specs

Write your complete architectural & design re-challenge to:
**`C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\M2-M9-rechallenge-claude.md`**

### Files to Review
1. `.orchestration/specs/SEC-F15-2-pdf-hotfix-spec.md` (3-layer streaming `MAX_TEXT_CHARS`, `_GlyphBudgetDevice`, `page.flush_cache()`, `\n\n` join accounting, `TextTooLongError` vs `InvalidPDFError` separation).
2. `.orchestration/specs/SHARED-DATA-MODEL.md` (`EvidenceRef` / `RelationMember` / `NodeRelation` unified model, exactly-once ownership + relation reference invariant, `b3-v1` vs `b3-v2` version gating, wire compactness, global safety invariant `C-2`, unified `AlignmentBudget` table `C-4`, canonical dependency DAG `C-5`).
3. Revised specs `.orchestration/specs/M2-P2a-spec.md` through `M9-Phase7-hardening-spec.md`:
   - **M2:** unified $\kappa(\ell)$ for `category` & `change_types`, `alignment.py:316-317` update, `b3-v2` version gating + `b3-v1` compat, `FORMAT_CHANGED`, `'anchor'` segment in `evidence.ts`, null omission (`M2-6`), dotted `khoản \d+(?:\.\d+)?` & NFC+ws unresolved key (`M2-7`).
   - **M3:** `DEC-F02-20261201` Two-Pass Multi-Evidence Recovery (`0.70` cross-parent beats `0.40+0.40` weak locals in Pass 1; multi-evidence Pass 2 + zero-content refusal), quantized `Q=10**9` primary + exact-numerator `position_similarity` + $L_2^2$ + key-agnostic `1e-12` `uncross` + 5-mode matrix (0/370 & 0/636 crossings), `title_similarity` bound only (parser deferred to M4), F-03C punctuation-stripped residue, F-08 newline-collapsed sentence boundary with abbreviations, F-10 cached per-parent modality.
   - **M4:** NBSP/BOM normalized `heading_span`, owning-node `table_grid` preserving 2-level tree, `has_inline_body` flag, internal wrap-invariant sentence splitter, `layout_bbox`, `paragraph_boundaries`, expanded `CURRENCY_START`, 2-col signature & bilingual refusal.
   - **M5:** Non-circular 2-stage router + explicit `processing_status`, warning-preserving `EXACT_MATCH`, per-document independence, schema-legal `PARAGRAPH_MOVE` via `NodeRelation`.
   - **M6:** Equal-Key Hash Join BEFORE E2 (`M6-1`), boundary-exact single-pass subtree vectorization (`M6-2`), `MAX_INDEX_POSTINGS` + missing-entry default + scope-aware lazy title recompute + Fenwick smallest-index tie-break (`M6-4`), post-M3+M5 dense differential reference.
   - **M7:** Closed-form composite score $S(L, R)$ + shared fitted IDF + stopword-filtered content tokens + asymmetric-split rule (`+0.02` + deleted-portion coverage) + deterministic set packing + `NodeRelation` + `RelationMember.label_change` + `MAX_RECOVERY_WORK` + net-diff safety guard.
   - **M8:** Ordinal-excluded business key maximizing non-key agreement (`M8-1`), `TableDiffResult` schema + isolated table budget (`M8-2`), header/duplicate-header/merged-cell refusal + H3a6 cell guard (`M8-3`).
   - **M9:** Anchor-Guided Local Diff + step-capped Myers + coarse-replace fallback (`F-16`, `M9-1`), raw-span NFC diff (`F-09`, `M9-2`), owner-marker safe temp sweep (`F-17`, `M9-3`), reversal-invariant 1D DP with `(min, max)` tie-break on exact & changed entities (`F-20`, `M9-4`), `A-N7` combining-mark cap, OS worker RAM cap, single parent validation, dependency/secret scans (`M9-5`).
4. `.orchestration/specs/TRACEABILITY-MATRIX.md` (check `T-1`..`T-7` resolved) & `.orchestration/specs/ALGORITHM-RESEARCH.md` (check all 10 algorithms individually across all 17 axes truthfully!).

### Required Verdict Table in `M2-M9-rechallenge-claude.md`
Emit a top-level verdict table with **one explicit verdict (`APPROVED` | `CHANGES_REQUIRED` | `BLOCKED`)** for EACH item:
`SEC-F15.2`, `SHARED-DATA-MODEL`, `M2`, `M3`, `M4`, `M5`, `M6`, `M7`, `M8`, `M9`, `TRACEABILITY-MATRIX`, `ALGORITHM-RESEARCH`.
For any item NOT `APPROVED`, state exact minimal counterexamples and concrete required fixes.

---

End your final output after writing both files with the exact marker line:
`AEDD-DONE`
