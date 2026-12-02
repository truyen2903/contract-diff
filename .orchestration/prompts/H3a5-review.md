# Mode B Manual Handoff Package #1 — Claude Code (Independent Review of H3a5 + Design Challenge of Milestones 2–9)

- **Target Agent:** Claude Code (Architect & Independent Reviewer)
- **Mode:** `MODE_B = MANUAL_HANDOFF` (Read-only review & design challenge; DO NOT modify source files!)
- **Workspace:** `C:/Users/Admin/contract-diff-aedd` (branch `aedd/integration`, HEAD `4cb6259` + uncommitted H3a5 Safety Net)
- **Python:** `C:/Users/Admin/contract-diff/.venv/Scripts/python.exe`

---

## PART 1 (PRIORITY — UNBLOCKS DEMO RELEASE): Independent Review of H3a5 Safety Net

### Context
- Codex implemented `H3a` → `H3a4`.
- Antigravity performed the independent review of `H3a4` (`.orchestration/reviews/H3a4-R-agy.md`) and found **4 blocking defects** (confirming all 4 hypotheses) + **3 minor/medium findings**:
  - **B1:** Modal phrases & `following_word` crossed sentence/punctuation boundaries (`không. Cần` → `không cần` passed silently; `không. Cần` → `không. Xem` false-alarmed).
  - **B2:** Partial entity overlap masked entire tokens (`05/03/2026.5` → `5/3/2026.9` and `+05/03/2026` → `-5/3/2026` passed silently with `LOW`, `needs_review=False`).
  - **B3:** Partial opcode overlap dropped tokens (`"-5"` → `"+5"` with opcode `[0, 1)`) and out-of-bounds opcode spans crashed `_opcode_lookup` with `IndexError`.
  - **B4:** UI and HTML/print-PDF export were inconsistent with `needs_review` (`report.ts` dropped `UNCHANGED` rows with `needs_review=true`, omitted `row.warnings` and `page_warnings`, showed `review_reasons` when `needs_review=false`; `App.tsx` claimed `"đã được xử lý đầy đủ"` when `page_warnings` had `EMPTY_OR_SCANNED_PAGE`; `AnalysisPanel.tsx` omitted `row.warnings`).
  - **M1:** Unary sign delimiters missed `[ { : ; , =` (`Mức phạt:-5` → `Mức phạt:+5`, `Hệ số=-5` → `Hệ số=+5`).
  - **M2:** `VNÐ` (`U+00D0`) missing from `_UNITS`.
  - **M3:** `"thể"`, `"nên"` missing from `_MODAL_TAILS` (`không thể bán` → `không nên bán`).
- Antigravity implemented the fix (`H3a5`) with strict TDD and ran full verification:
  - Backend pytest: **1242 passed in 97.46s** (`PYTEST_EXIT=0`)
  - Frontend: **26 passed (7 files)**, `tsc -b` 0 errors, `oxlint` 0 warnings/errors, `vite build` OK
  - `experiments.check_phase_a_compat`: **14/14 matched**
  - `experiments.aedd.harness --repeat 3` (`.orchestration/runs/after-h3a5-verify.json`): **27/27 deterministic**, zero quality regression vs `after-h3a4-verify.json`
  - `probe_guard.py`: **17/17 expected**
  - Linearity 10k → 100k: **9.98× – 11.99×**
  - Property-based randomized fuzz (1,000 adversarial Vietnamese cases with NFD, astral, overlapping/invalid entities & opcodes): **0 exceptions, 100% deterministic, 0 symmetry mismatches (`0.91s`)**
  - HTTP API E2E smoke (`TestClient` on `/api/v1/comparisons/structured/text` + `/api/v1/comparisons/structured/pdf` using real fixtures `contract_old.pdf`/`contract_new.pdf`): **all HTTP 200**, `StructuredComparisonResponse` valid, `b3-priority-v2`
  - Frozen pilot `output/` in `C:/Users/Admin/contract-diff`: **untouched** (`git diff 6dd3d8c -- output` empty)

### Files to Review (Uncommitted Diff against `4cb6259`)
- Backend:
  - `app/engines/change_guard.py` (new)
  - `app/engines/compact_alignment.py`
  - `app/engines/review_priority.py`
  - `app/schemas/alignment.py`
  - `tests/test_change_guard.py` (new)
  - `tests/test_review_priority.py`
- Frontend:
  - `frontend/src/semanticStage.ts`
  - `frontend/src/semanticStage.test.tsx`
  - `frontend/src/report.ts`
  - `frontend/src/report.test.ts`
  - `frontend/src/components/AnalysisPanel.tsx`
  - `frontend/src/App.tsx`

### Review Checklist (Independent Verification Required)
1. Verify mathematical & edge-case correctness of `app/engines/change_guard.py`:
   - Contiguity (`_adjacent`) for compounds, number words, `following_word`, and `_MODAL_TAILS` (punctuation, newlines, paragraph breaks, NFD combining marks, astral offsets).
   - Full-token masking invariant `(masked[end] - masked[start]) == (end - start)` — verify it never causes spurious false alarms on `money_spelled_raw` and never hides unmasked digits/signs.
   - Intersection opcode scan (`_valid_span` + two-pointer `cursor`/`scan`) — verify $O(T + C)$ linearity, no skipped straddling tokens, no crashes on invalid/out-of-bounds spans.
   - Confirm `review_priority` and `semantic_signals` are untouched by the guard, `needs_review == bool(warnings)`, and `30 ngày → 90 ngày` remains `HIGH` with `needs_review=True`.
2. Verify frontend & HTML/print-PDF consistency (`semanticStage.ts`, `report.ts`, `AnalysisPanel.tsx`, `App.tsx`):
   - `UNCHANGED` rows with `needs_review=true` preserved in HTML export.
   - Zero XSS regressions (100% `escapeHtml` on every dynamic field including `warnings`, `page_warnings`, `delta.summary`); CSP `default-src 'none'; style-src 'unsafe-inline'` intact.
   - No misleading `"đã được xử lý đầy đủ"` when `result.needs_review` is true.
3. Verify test integrity: no weakened/skipped tests; only `test_high_date_change_requires_review` updated per approved business policy.
4. Provide explicit verdict for Part 1: **`APPROVED`** or **`CHANGES REQUIRED`** (with concrete repro for any blocking finding).

---

## PART 2 (PARALLEL DESIGN CHALLENGE — UNBLOCKS PHASES 1–7): Review Technical Specs for Milestones 2–9

Read and adversarially challenge each specification in `.orchestration/specs/`:
1. `.orchestration/specs/M2-P2a-spec.md` (Milestone 2 — P2.a Multi-Dimensional Change Evidence & Number Labels)
2. `.orchestration/specs/M3-alignment-correctness-spec.md` (Milestone 3 — F-02, F-19 $L_2^2$ Supermodular Proof, F-22, F-03A/C, F-08, F-10)
3. `.orchestration/specs/M4-Phase1-unified-doc-spec.md` (Milestone 4 — Phase 1 Unified Document Representation)
4. `.orchestration/specs/M5-Phase3-router-spec.md` (Milestone 5 — Phase 3 Adaptive Diff Router)
5. `.orchestration/specs/M6-Phase4-pruning-scalability-spec.md` (Milestone 6 — Phase 4 Exact Prefix Filtering E1–E5, Fenwick LIS $O(K \log K)$, Streaming PDF)
6. `.orchestration/specs/M7-Phase5-relationship-recovery-spec.md` (Milestone 7 — Phase 5 Relationship Recovery)
7. `.orchestration/specs/M8-Phase6-table-diff-spec.md` (Milestone 8 — Phase 6 Table Diff)
8. `.orchestration/specs/M9-Phase7-hardening-spec.md` (Milestone 9 — Phase 7 Integration & Production Hardening)
9. `.orchestration/specs/TRACEABILITY-MATRIX.md` (Master Prompt + P0.2 Audit 1-to-1 Traceability)
10. `.orchestration/specs/ALGORITHM-RESEARCH.md` (17-Axis Algorithm Research & Trade-Off Evaluation)

For each spec, check:
- Mathematical invariants, exactness proofs (especially F-19 $L_2^2$ tie-breaker, Phase 4 E2 Cauchy–Schwarz bound & Fenwick LIS equivalence, P2.a label span & anchor invariants).
- Schema backward compatibility & existing test compatibility.
- Hidden edge cases, failure modes, security risks, and complexity traps.
- Return per-spec verdict (`APPROVED` / `REVISE` with exact corrections).

Save or return your full review so Antigravity can save it to `.orchestration/reviews/H3a5-R-claude.md`, execute the H3a5 release (commit + fast-forward into `phase-a-hardening`), and immediately launch Milestone 2 (`P2.a`).
