# AEDD Requirements Traceability Matrix (Master Prompt §5–§16 & P0.2 Audit)

- **Single Source of Truth:** `docs/implementation/aedd-handoff-20261201.md` (original AEDD Master Prompt) + `.orchestration/reviews/P0.2-agy.md` + `.orchestration/known-issues.md`
- **Last Updated:** 2026-12-01 (Antigravity Master Orchestrator)
- **Verification Convention:** `PASSED` = verified + independently reviewed + committed; `REVIEW_REQUIRED` = implemented + verified + waiting on Gate 6 independent review; `SPEC_READY` = mathematical spec & Mode B Task Package complete, gated behind upstream milestone.

---

## 1. Phase 0–7 Roadmap Requirements Traceability

| Req ID | Master Prompt Requirement | Milestone / Task | Spec & Prompt | Target Modules | Verification / Benchmark Metric | Current Status |
|---|---|---|---|---|---|---|
| **P0-1** | Pipeline audit, bottleneck profiling, N01 analysis, dev dataset, dependency graph | `P0.1`–`P0.5` | `architecture.md`, `reviews/P0.2-agy.md` | `experiments/aedd/`, `.orchestration/` | `runs/before-6dd3d8c-v2.json` (`27` cases), supervisor approved `P0.5-V4` | **PASSED** (`4cb6259`) |
| **H1-H2** | Linear number scanning (ReDoS F-14) & safe decimal/grouping parsing (F-01) | `H1-H2`..`H1-H2d` | `prompts/H1-H2c.md`, `H1-H2d.md` | `entity_extractor.py`, `entity_delta.py`, `layout_cleaner.py` | `1019`+ backend tests, `H-R4-agy.md` approved, `8k` digits `33.5s → 0.03s` | **PASSED** (`f24137a`, merged to demo) |
| **H3-SN** | Safety net for unexplained numbers/negations & date/duration `needs_review=True` without raising priority | `H3a`–`H3a5` | `reviews/H3a4-R-agy.md`, `prompts/H3a5-review.md` | `change_guard.py`, `compact_alignment.py`, `review_priority.py`, `alignment.py`, `frontend/src/{semanticStage,report,App,AnalysisPanel}.*` | `1242` backend + `26` frontend + `1000`-case fuzz (`0` asym) + HTTP/PDF E2E + `14/14` compat + `27/27` harness | **REVIEW_REQUIRED** (awaiting Claude `H3a5-R`) |
| **P2-1** | Multi-dimensional `change_types` (`CONTENT_MODIFIED`, `RENUMBERED`, `MOVED`, `PARENT_CHANGED`, `ADDED`, `DELETED`, reserved `SPLIT`/`MERGED`/`FORMAT_CHANGED`) | `P2.a` (M2) | `specs/M2-P2a-spec.md`, `prompts/P2a-change-evidence.md` | `clause_aligner.py`, `alignment.py` | `tests/test_change_evidence.py`, schema validator | **SPEC_READY** |
| **P2-2** | Independent `label_change` (`old_span`/`new_span` number-only before `body_offset`), zero-length `WordChange.old_anchor`/`new_anchor` | `P2.a` (M2) | `specs/M2-P2a-spec.md` | `similarity.py`, `compact_alignment.py`, `alignment.py` | `4/4` `LABEL` dev cases (`0/1 → 1/1`), `validate_edits` | **SPEC_READY** |
| **P2-3** | Single-source UI + API + HTML export evidence (`frontend/src/evidence.ts`) | `P2.a` (M2) | `specs/M2-P2a-spec.md` | `evidence.ts`, `DiffPane.tsx`, `report.ts`, `types.ts`, `api.ts` | `evidence.test.ts`, `report.test.ts`, CSP & `escapeHtml` | **SPEC_READY** |
| **P1-1** | Missing-space headings (`2.Tên`) without false-splitting decimals/dates/amounts (`2.75`, `07.11.2034`, `6.240.000`) | `P1` (M4) | `specs/M4-Phase1-unified-doc-spec.md`, `prompts/P1-unified-doc.md` | `contract_parser.py`, `similarity.py` | `dev_heading_no_space` `structure_ok: true`, `dev_numeric_non_headings` `structure_ok: true` | **SPEC_READY** |
| **P1-2** | Inline heading concatenated with body, line-wrap/page-break continuity, raw vs normalized separation | `P1` (M4) | `specs/M4-Phase1-unified-doc-spec.md` | `contract_parser.py`, `layout_cleaner.py` | `dev_long_inline`, `tests/test_unified_document.py` | **SPEC_READY** |
| **P1-3** | Unified `label_span`, `heading_span`, `body_span`, `sentence_spans`, conservative `TABLE` metadata, lossless `source_segments`/`bbox` | `P1` (M4) | `specs/M4-Phase1-unified-doc-spec.md` | `contract_parser.py`, `compact_alignment.py`, `alignment.py` | `CompactNode` span validators, `test_unified_document.py` | **SPEC_READY** |
| **P3-1** | Dual-version per-region Adaptive Diff Router (`EXACT_MATCH`, `TEXT_DIFF`, `STRUCTURED_DIFF`, `TABLE_DIFF`, `GLOBAL_ALIGNMENT`, `RECOVERY`, `UNRESOLVED`, `PARTIAL`/`FAILED`) | `P3-ROUTER` (M5) | `specs/M5-Phase3-router-spec.md`, `prompts/P3-router.md` | `diff_router.py`, `clause_aligner.py`, `compact_alignment.py`, `alignment.py` | `dev_identical` `score_work=0`, `dev_moved_paragraph` `MOVE 1/1`, `test_diff_router.py` | **SPEC_READY** |
| **P4-1** | Exact Candidate Pruning (E1 Inverted Index, E2 IDF Prefix Filtering / WAND, E3 Global Anchors, E4 Unique-Key Dedup, E5 Upper-Bound Title/Recovery Pruning) | `P4-PRUNING` (M6) | `specs/M6-Phase4-pruning-scalability-spec.md`, `prompts/P4-pruning.md` | `clause_aligner.py`, `similarity.py` | `test_pruning_differential.py` (200+ random cases bit-for-bit exact), `dev_over_budget` `230/230` with unchanged limits | **SPEC_READY** |
| **P4-2** | $O(K \log K)$ Fenwick Tree Weighted LIS, single-pass subtree vectorization, streaming PDF extraction (`F-15`), incremental B3 | `P4-PRUNING` (M6) | `specs/M6-Phase4-pruning-scalability-spec.md` | `clause_aligner.py`, `pdf_extractor.py`, `jobs.py`, `compact_alignment.py` | `F-21A`/`F-21B`/`F-15` tests, `dev_long_document` speedup vs `0.565s` | **SPEC_READY** |
| **P5-1** | Suspicious Relationship Recovery: `ONE_TO_ONE`, `ONE_TO_MANY` (`SPLIT`), `MANY_TO_ONE` (`MERGE`), bounded `MANY_TO_MANY`, `CROSS_TYPE`, non-forcing `UNRESOLVED` | `P5-RECOVERY` (M7) | `specs/M7-Phase5-relationship-recovery-spec.md`, `prompts/P5-recovery.md` | `relationship_recovery.py`, `clause_aligner.py`, `diff_router.py`, `alignment.py` | `dev_split` & `dev_merge` `MOVE 1/1` + `LABEL 1/1`, `dev_unrelated` `0` false matches | **SPEC_READY** |
| **P6-1** | Simple Table Diff: grid validation, header matching, column reorder, stable row key + Hash Join, row LIS move, cell diff + source mapping, conservative complex-table refusal | `P6-TABLES` (M8) | `specs/M8-Phase6-table-diff-spec.md`, `prompts/P6-tables.md` | `table_diff.py`, `diff_router.py`, `compact_alignment.py`, `alignment.py`, `frontend/` | `dev_table_reorder` `MOVE 1/1`, `test_table_diff.py` (GATED behind P5!) | **SPEC_READY** |
| **P7-1** | Production Hardening: API compat, responsive UI, HTML/print-PDF export, incomplete/unresolved states, timeout/cancellation/temp cleanup, security checks, docs & §16 Final Report | `P7-HARDENING` (M9) | `specs/M9-Phase7-hardening-spec.md`, `prompts/P7-hardening.md` | `text_diff.py`, `entity_delta.py`, `worker.py`, `jobs.py`, routes, `StructuralTree.tsx`, `report.ts`, `README.md` | `test_production_hardening.py`, `14/14` compat, 12 Quality Gates | **SPEC_READY** |

---

## 2. Audit Findings (`F-01` – `F-23`, `P1-NOSPACE`, `P2-LABEL`) Traceability

| Finding | Severity | Runtime Reproduced? | Assigned Milestone | Status |
|---|---|---|---|---|
| `F-01` | Critical | Yes (`audit_p02.py`) | `H1-H2` | **PASSED & MERGED** (`f24137a`) |
| `F-02` | Critical | Yes (`audit_p02.py`) | `M3-ALIGN` | **SPEC_READY** (`M3-alignment-correctness-spec.md`) |
| `F-03A` | High | Yes (2026-12-01 probe) | `M3-ALIGN` | **SPEC_READY** |
| `F-03B` | High | Yes (`audit_p02.py`) | `H3a5` | **REVIEW_REQUIRED** (fixed, verified) |
| `F-03C` | High | Yes (2026-12-01 probe) | `M3-ALIGN` | **SPEC_READY** |
| `F-04` | High | Yes (`audit_p02.py`) | `H3a5` (safety net) | **REVIEW_REQUIRED** (flagged by guard) |
| `F-05` | High | Yes (`audit_p02.py`) | `H3a5` (safety net) | **REVIEW_REQUIRED** (flagged by guard) |
| `F-06A/C` | High | Yes (`audit_p02.py`) | `H3a5` (safety net) | **REVIEW_REQUIRED** (flagged by guard) |
| `F-07.1` | Medium | Yes (`audit_p02.py`) | `P2.a` | **SPEC_READY** |
| `F-07.2–5` | Medium | Yes (2026-12-01 probe) | `P2.a` | **SPEC_READY** |
| `F-07.6` | Medium | **No** (both already `HIGH` via `AMBIGUOUS_ENTITY`) | N/A | **CLOSED (Not Reproduced)** |
| `F-08` | Medium | Yes (`audit_p02.py`) | `M3-ALIGN` | **SPEC_READY** |
| `F-09` | Medium | Yes (2026-12-01 probe) | `P7-HARDENING` | **SPEC_READY** (compat-gated) |
| `F-10` | Low | Yes (2026-12-01 probe) | `M3-ALIGN` | **SPEC_READY** |
| `F-11` | High | Yes (2026-12-01 probe) | `H3a5` | **REVIEW_REQUIRED** (fixed in `report.ts`) |
| `F-12` | High | Yes (2026-12-01 probe) | `H3a5` (UI/export) | **REVIEW_REQUIRED** (fixed in `App.tsx`, `report.ts`) |
| `F-13` | Medium | Code-verified (repro test in P7) | `P7-HARDENING` | **SPEC_READY** |
| `F-14` | Critical | Yes (`audit_p02.py`) | `H1-H2` | **PASSED & MERGED** (`f24137a`) |
| `F-15` | High | Code-verified (`extract_pdf_file` lacks `MAX_TEXT_CHARS`) | `P4-PRUNING` | **SPEC_READY** |
| `F-16` | High | Yes (`diff_words` unbounded on alternating tokens) | `P7-HARDENING` | **SPEC_READY** |
| `F-17` | Medium | Code-verified (`worker.py` `rmtree(ignore_errors=True)`) | `P7-HARDENING` | **SPEC_READY** |
| `F-18` | Low | Yes (2026-12-01 `TestClient` reflected `../../../etc/passwd`) | `P7-HARDENING` | **SPEC_READY** |
| `F-19` | High | Yes (`audit_p02.py`) | `M3-ALIGN` | **SPEC_READY** ($L_2^2$ exact proof) |
| `F-20` | Low | Yes (2026-12-01 probe) | `P7-HARDENING` | **SPEC_READY** (1D optimal DP) |
| `F-21A/B` | High | Yes (`F-21A` 361 KB overflows `MAX_SCORE_WORK`) | `P4-PRUNING` | **SPEC_READY** |
| `F-22` | High | Yes (`audit_p02.py`: `5.67M > 5M`) | `M3-ALIGN` / `P1` | **SPEC_READY** |
| `F-23` | Medium | Code-verified (`report.ts` fixed in H3a5; rest P4/P7) | `H3a5`, `P4`, `P7` | **IN PROGRESS / SPEC_READY** |
| `P1-NOSPACE` | High | Yes (2026-12-01 probe + `dev_heading_no_space`) | `P1` | **SPEC_READY** |
| `P2-LABEL` | High | Yes (`before-6dd3d8c-v2.json`: `4/4 LABEL 0/1`) | `P2.a` | **SPEC_READY** |
