# Technical Specification — Milestone 9 (Phase 7): Integration & Production Hardening

- **Phase:** AEDD Phase 7 (Final Integration, Security Hardening, UI/Export Polish, Documentation & Final Evidence Report)
- **Resolves Remaining Verified Audit Findings:** `F-13` (`StructuralTree` collapse logic), `F-16` (Phase A unbounded `SequenceMatcher`), `F-17` (temp file cleanup & startup sweep), `F-18` (Phase A unsanitized filename reflection), `F-20` (`pair_entities` symmetry), `F-23.3` (duplicate pickle/JSON/Pydantic passes), `MAX_B3_HTML_BYTES` enforcement, `URL.revokeObjectURL` deferral, plus verified `F-09` (Phase A NFD handling — gated on Phase A compat policy)
- **Author:** Antigravity (Master Orchestrator)
- **Status:** READY FOR CLAUDE CODE DESIGN CHALLENGE (Implementation after Phase 6 Quality Gate)

---

## 1. Security & Reliability Hardening Checklist

1. **`F-16` — Bounded Phase A Diff (`app/engines/text_diff.py`, `app/core/jobs.py`):**
   - Enforce `MAX_DIFF_PAIR_WORK` and `MAX_CHANGE_OPCODES` (or linear anchor pre-splitting) on `/api/v1/comparisons/text` and `/api/v1/comparisons/pdf` so adversarial 500 KB alternating token inputs return fast HTTP 422 instead of 30s worker timeout (`504`) / `503 SERVER_BUSY`.
   - Must preserve 14/14 `experiments.check_phase_a_compat` byte-for-byte!
2. **`F-17` — Ephemeral Temp File Hardening (`app/core/worker.py`, `app/main.py`):**
   - Add startup sweep cleaning stale `contractdiff-*` directories older than `COMPARISON_TIMEOUT_SECONDS * 2` (never touching active workers).
   - Add bounded retry (3× with short backoff) + structured warning log (no contract contents!) when `shutil.rmtree` encounters transient Windows AV/indexer file locks.
   - Set restrictive directory permissions (`0700` on POSIX; private user temp dir verified on Windows).
   - Verify zero temp files remain after normal completion, timeout (`504`), worker crash (`500`), and client cancellation.
3. **`F-18` — Filename Sanitization (`app/api/routes/comparisons.py`, `app/api/routes/documents.py`, `app/services/document_service.py`):**
   - Reuse `safe_filename` from `structured.py` (basename-only, strip control chars/CRLF, cap length) across all PDF endpoints so path traversal strings and CRLF log injection cannot be reflected in JSON or error `detail`!
   - Confirm `check_phase_a_compat` 14/14 unaffected (valid filenames like `old.pdf`, `bad.pdf` remain identical).
4. **`F-20` — Symmetric Entity Exact-Key Cancellation (`app/engines/entity_delta.py`):**
   - Replace greedy left-to-right exact-key cancellation (`lines 82-92`) with deterministic minimum-distance 1-to-1 matching per key group (identical under `(old, new)` ↔ `(new, old)` reversal, e.g. small bipartite min-cost matching or sorted-index optimal matching for 1D positions — theorem: in 1D, matching sorted positions $a_1 \le \dots \le a_p$ to $b_1 \le \dots \le b_q$ minimizing $\sum |a_i - b_{\pi(i)}|$ is solved optimally by DP in $O(pq)$ and is strictly symmetric!).
5. **`F-23.3` — Eliminate Duplicate Validation & Serialization (`app/core/jobs.py`, `app/services/structured_comparison_service.py`):**
   - Validate once, avoid redundant `json.dumps` / `pickle.dumps` double encoding while preserving exact `MAX_COMPACT_BYTES` enforcement.
6. **Frontend & Export Polish (`F-13`, `report.ts`, Responsive UI):**
   - Fix `StructuralTree.tsx:11-16`: resolve article ownership via `node.parent_id` map instead of `visible.at(-1)?.articleKey`, so collapsing `Điều 2` NEVER hides `SIGNATURE`, `PARAGRAPH`, or `ADDED` clauses belonging to `Điều 1`!
   - Enforce `MAX_B3_HTML_BYTES` guard in `report.ts` (with graceful user warning if exceeded); defer `URL.revokeObjectURL(url)` via `setTimeout(..., 1000)` to prevent premature download cancellation.
   - Verify responsive layout at `390px`, `768px`, `1024px`, `1440px`, incomplete (`INCOMPLETE_BUDGET`) and `UNRESOLVED` UI states, and zero XSS / intact CSP.
7. **Phase A NFD Policy (`F-09`):**
   - Document or apply NFC normalization in Phase A only after confirming `check_phase_a_compat` (none of the 14 compat cases use NFD, so normalizing Phase A inputs or providing canonical Vietnamese handling can be checked directly against `check_phase_a_compat`!).

---

## 2. Documentation & Final Evidence Report (Master Prompt §8 & §16)

Update before final sign-off:
1. `README.md`: AEDD architecture overview, new safety-net review policy (`b3-priority-v2`), multi-dimensional change evidence, Adaptive Router, Table Diff, explicit support matrix (Supported / Conditionally Supported / Out of Scope per Master Prompt §8).
2. Final Evidence Report covering ALL 14 mandatory sections of Master Prompt §16 (distinguishing verified results, inferred behavior, and any remaining limitations):
   1. Implemented architecture summary
   2. Root causes of all resolved issues
   3. Per-module change inventory
   4. Architecture decisions & rationale
   5. Test results across all 10 test categories (Unit, Integration, E2E, Regression, Property-based, Differential, Performance, Stress, Security, Adversarial)
   6. Before/After benchmarks (`before-6dd3d8c-v2.json` vs final `after-phase7-final.json`)
   7. Regression analysis & Phase A compatibility (`14/14`)
   8. Security verification report
   9. All 12 Quality Gates status & evidence
   10. Remaining known issues / limitations
   11. Unsupported document classes
   12. Complete Implementer vs Independent Reviewer audit trail per milestone
   13. Quota / handoff history
   14. Open / deferred items (must be empty for `GOAL_ACHIEVED`).
