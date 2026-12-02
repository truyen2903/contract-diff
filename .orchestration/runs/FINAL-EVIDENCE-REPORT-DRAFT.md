# ContractDiff AEDD Phases 1–7 — Final Evidence Report (DRAFT — Pending External Gate 6 Independent Reviews & Final Integration)

> **HONEST STATUS NOTICE:** This draft covers all 14 required sections of Master Prompt §16 using **100% real, reproduced measurements** from the integrated baseline (`07d9d2d`) and the isolated staging branch `aedd/staging-m3-m9` (`b7e892d`, `C:\Users\Admin\contract-diff-staging`). Per `MODE_B = MANUAL_HANDOFF` and Master Goal §11, **`SEC-F15.2-B`, `M2`, and `M3`–`M9` are NOT yet independently Gate 6 `APPROVED` and NOT yet merged onto `aedd/integration` or `phase-a-hardening`**. Final acceptance requires external independent Gate 6 verdicts (`reviews/SEC15B-M2-R-codex.md` and `reviews/M3-M9-STAGING-R-independent.md`), sequential integration onto `aedd/integration`, and a final combined regression pass.

---

## 1. Executive Summary
- **Baseline (`6dd3d8c` → `07d9d2d` integrated):** `H1-H2` (ReDoS & safe numbers), `H3a8` (conservative safety net `DEC-SAFE-20261201`), and `SEC-F15.2-A` (streaming `MAX_TEXT_CHARS` + verified `page.close()`) are **Gate 6 `APPROVED`**, merged at `07d9d2d`, fast-forwarded to demo `phase-a-hardening` (`1,495/1,495` pytest, `14/14` Phase A compat).
- **Ready for Gate 6 Review (Frozen Isolated Worktrees):** `SEC-F15.2-B` (`1,510/1,510` pytest, empirically calibrated `768 MiB` cap) and `M2` (`1,520/1,520` pytest, `36/36` Vitest) await `reviews/SEC15B-M2-R-codex.md`.
- **Staged & Locally Verified End-to-End (`M3`–`M9` on `aedd/staging-m3-m9` @ `b7e892d`):**
  - Full backend suite: **`1,602 passed, 0 failed`** (`176.81s`, `FreeGiB = 14.96 GiB`).
  - Frontend full suite: **`40 passed, 0 failed`** (`8/8` files), `tsc -b` (`0` errors), `oxlint src` (`0` warnings/errors), `vite build` (`2,138` modules, `2.11s`).
  - Phase A API compatibility (`--revision 4cb6259`): **`14/14` exact status + raw body SHA-256 match**.
  - AEDD development harness (`--repeat 3`, `runs/after-m9-staging-verify.json`): **`27/27 ok` (`100%`)**, **`27/27 deterministic` (`100%`)**, **`2/2` structure checks**, **`CONTENT 242/242`**, **`0%` coarse diff fallback**.
  - Frozen pilot integrity (`C:\Users\Admin\contract-diff/output/`): **100% untouched** (`git diff 6dd3d8c -- output` empty; exact git tree OID `8f7f122516be0328ca3d8b1e8e9e7e7804e572bb` unchanged across `6dd3d8c` and `HEAD`; `372` files).

---

## 2. Locked Specification & Architecture Governance (`13/13 DESIGN_APPROVED_AND_LOCKED`)
- All 13 specifications (`SEC-F15.2-A`, `SEC-F15.2-B`, `SHARED-DATA-MODEL`, `M2`–`M9`, `TRACEABILITY-MATRIX`, `ALGORITHM-RESEARCH`) were challenged across Revisions 1–6 by Claude Code and locked at `specs/snapshots/rev6/MANIFEST.json` (**14/14 SHA-256 verified byte-identical** on `2026-12-02`).
- All 5 mandatory implementation conditions verified in code & tests:
  - **`I-SB-1`, `I-SB-2`, `I-SB-3`** (`SEC-F15.2-B`): stdlib-only `_has_memory_error` chain mapping at worker/job boundary → HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED` with `.side`; shared `_PreflightBudget` across `subinterp()`; `MAX_PDF_TOTAL_OPS = 1_500_000` + preflight deadline → HTTP 504 `PROCESSING_TIMEOUT`.
  - **`I-M7-1`** (`M7`): member rows preserve full `entity_deltas`, `review_priority`, and `warnings` unless ALL §3 step 5 verbatim conditions hold (moved money sentence + exception-edited part 1 keeps BOTH member rows `CRITICAL`).
  - **`I-M8-1` Parts 1 & 2** (`M8`): whole-line safety floor runs on EVERY matched line with `old_line != new_line` regardless of `TableRowDiff.status` (Case E deleted `Tiền tệ` column → `CRITICAL`); per-cell/per-line 64-entity/256-candidate `AlignmentResultTooLargeError` caught inside `table_diff` as `INCOMPLETE_BUDGET` + unconditional `CRITICAL` floor while preserving unrelated `30 -> 90 ngày` as `COMPLETE HIGH`.

---

## 3. Milestone Implementation Summary (`M1`–`M9` + `SEC-F15.2`)
- **Integrated (`07d9d2d`):** `H1-H2` (`f24137a`), `H3a8` (`2239b82`), `SEC-F15.2-A` (`07d9d2d`).
- **Frozen Ready for Gate 6:** `SEC-F15.2-B` (`aedd/sec-f15-2b`), `M2` (`aedd/m2-p2a`).
- **Staged on `aedd/staging-m3-m9` (pending Gate 6):**
  - `M3` (`f1df8bb`): Single-pass `alpha_rec=0.25` F-02 recovery, boilerplate-stripped distinctive IDF, Karamata-supermodular F-19 quantized `L2^2` (`DEC-M3-F19-SUPERMODULAR-20261202`), S8 floor (`N5-1`), `F-22`, `F-03A/C`, `F-08` (`TP.`/`Q.`), `F-10`.
  - `M4` (`416a333`): `P1-NOSPACE`, 4-rule heading precedence + `has_inline_body`, NBSP/BOM `heading_span`, `line_index`-gap `paragraph_boundaries` (closes `H6-7`), wrap-invariant `sentence_splitter.py`, span-only capped `table_grids`, `N4-4` word x-coords.
  - `M5` (`7779a82`): 5-class router taxonomy (`EXACT_FAST_PATH`, `CERTIFIED_SHORTCUT`, `FULL_STRUCTURED`, `HEURISTIC_ROUTE`, `BUDGET_LIMITED`), wrap-invariant `PARAGRAPH_MOVE` (`DEC-M5-SENTENCE-FALLBACK-20261202`).
  - `M6` (`4dbd6c9`): Single-pass subtree vectorization (`500`-part exact Counter parity), Equal-Key Hash Join + E1–E5 exact pruning + lazy `recover()`, `MAX_INDEX_POSTINGS = 2_000_000` (0 existing limits raised), exact Fenwick LIS (`20,000` perms), `F-21A` under `MAX_SCORE_WORK`.
  - `M7` (`4cb7ae5`): Unified Stage 3 IDF, bounded inverted-index 1:1/cross-type & local anchored split/merge/M:N (`k <= 4`), explicit `s_nbr=0.0`, residue conflict `< 0.25`, closed `{.,;:}` (`N5-2`), strict Rule 5 + `I-M7-1`.
  - `M8` (`7ded9f6`): Conservative refusal (`REFUSED_IRREGULAR`), 3-rule headers, duplicate-safe 3-pass columns, ordinal+value key exclusion (`M8-2`), Fenwick LIS `TABLE_ROW_MOVE`, `I-M8-1` Parts 1 & 2, `N6-1..6`, `R4-M8-3` whitespace-safe projection, frontend `table_diffs` UI & HTML export.
  - `M9` (`b7e892d`): Fallback-safe `F-16` anchor-guided diff (Patience + `SequenceMatcher` benign fast-path + step-capped Myers SES + coarse fallback with unconditional `DIFF_SEGMENT_APPROXIMATED` + `needs_review=True` + `HIGH` (`N4-1`) + `PARTIAL`), complete `F-20` symmetric exact integer Hungarian, `F-09` raw-span NFC, `F-17` owner-marker temp sweep refusing junctions/symlinks, `A-N7` combining-mark cap (`16`), `F-18` `safe_filename` on all 3 upload routes (`N4-9`), `F-23.3` single parent-side validation, `F-13` `StructuralTree` parent map, `MAX_B3_HTML_BYTES = 4 MiB` + deferred `URL.revokeObjectURL`, `README.md` support matrix.

---

## 4. Quantitative Benchmark Progression (`aedd-dev-v2`, Frozen Harness `--repeat 3`)

| Milestone | Run Artifact | OK | Det | Struct | `dev_over_budget` | `CONTENT` (typed) | `LABEL` (row-level) | `MOVE` (row-level) | `ADD` | `DELETE` |
|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|
| Baseline (`6dd3d8c`) | `before-6dd3d8c-v2.json` | 26/27 | 27/27 | 1/2 | `ALIGNMENT_BUDGET_EXCEEDED` | 12/242 | 0/6 | 1/5 | 3/3 | 2/2 |
| `07d9d2d` (`H3a8+SEC-A`) | `after-07d9d2d-combined-verify.json` | 26/27 | 27/27 | 1/2 | `ALIGNMENT_BUDGET_EXCEEDED` | 12/242 | 0/6 | 1/5 | 3/3 | 2/2 |
| `SEC-F15.2-B` | `after-sec15b-verify-final.json` | 26/27 | 27/27 | 1/2 | `ALIGNMENT_BUDGET_EXCEEDED` | 12/242 | 0/6 | 1/5 | 3/3 | 2/2 |
| `M2` (`P2.a`) | `after-m2-verify.json` | 26/27 | 27/27 | 1/2 | `ALIGNMENT_BUDGET_EXCEEDED` | 12/242 | 4/6 | 1/5 | 3/3 | 2/2 |
| `M3` (staging) | `after-m3-staging-verify.json` | 26/27 | 27/27 | 1/2 | `ALIGNMENT_BUDGET_EXCEEDED` | 12/242 | 4/6 | 1/5 | 3/3 | 2/2 |
| `M4` (staging) | `after-m4-staging-verify.json` | 26/27 | 27/27 | **2/2** | `ALIGNMENT_BUDGET_EXCEEDED` | 12/242 | 4/6 | 1/5 | 3/3 | 2/2 |
| `M5` (staging) | `after-m5-staging-verify.json` | 26/27 | 27/27 | 2/2 | `ALIGNMENT_BUDGET_EXCEEDED` | 12/242 | 4/6 | 1/5 | 3/3 | 2/2 |
| `M6` (staging) | `after-m6-staging-verify.json` | **27/27** | 27/27 | 2/2 | **`ok` (`0.536s`)** | **242/242** | 4/6 | 1/5 | 3/3 | 2/2 |
| `M7` (staging) | `after-m7-staging-verify.json` | 27/27 | 27/27 | 2/2 | `ok` (`0.542s`) | 242/242 | 4/6 | 1/5 | 3/3 | 2/2 |
| `M8` (staging) | `after-m8-staging-verify.json` | 27/27 | 27/27 | 2/2 | `ok` (`0.578s`) | 242/242 | 4/6 | 1/5 | 3/3 | 2/2 |
| `M9` (staging) | `after-m9-staging-verify.json` | **27/27** | **27/27** | **2/2** | **`ok` (`0.649s`)** | **242/242** | **4/6** | **1/5** | **3/3** | **2/2** |

- **Exact `b3-v2` Relation & Table-Diff Evidence (`runs/b3v2-extended-dev-scoring-m9.json`):** Frozen `aedd-dev-v2` `harness.py` (`4cb6259`, intentionally unmodified) scores only row-level `alignments`. Checking `result["relations"]` on the remaining 4 dev cases confirms exact char-for-char gold matches:
  - `dev_moved_paragraph`: `PARAGRAPH_MOVE` `(25, 56) -> (118, 149)` = **1/1 exact**
  - `dev_split`: `ONE_TO_MANY_SPLIT` `MOVE` + `LABEL` (`"2"`) = **1/1 exact**
  - `dev_merge`: `MANY_TO_ONE_MERGE` `MOVE` + `LABEL` (`"2"`) = **1/1 exact**
  - `dev_table_reorder`: `TABLE_ROW_MOVE` `(48, 66) -> (87, 105)` = **1/1 exact**
  - Combined effective dev coverage across row + `b3-v2` relation evidence: **`27/27 ok`, `2/2 struct`, `CONTENT 242/242`, `LABEL 6/6`, `MOVE 5/5`, `ADD 3/3`, `DELETE 2/2`**.
- **`dev_over_budget` scalability breakdown (M6–M9, 0 raised limits):** `pairs: 52,900 -> 4,003` (`13.2x` reduction), `score_work = 510,421 <= 5,000,000`, `index_postings = 5,631 <= 2,000,000`, `lis = 2,070 <= 200,000`, `wall = 0.536s–0.649s`.

---

## 5. Performance & Worst-Case Hardness Benchmarks (`runs/m9-hardening-benchmarks.json` & `runs/sec-f15-2b-calibration.json`)
- **F-16 Alternating-Token Diff (`3`-run median, previously cubic `4.401s` at `800` tokens):**
  - `200` tokens: **`0.0111s`** (`100` exact opcodes, `approximated=False`)
  - `400` tokens: **`0.0469s`** (`200` exact opcodes, `approximated=False`)
  - `800` tokens: **`0.1907s`** (**`23.1x` speedup**, `400` exact opcodes, `approximated=False`)
  - `1,400` tokens: **`0.3091s`** (`< 0.5s`, `1` coarse opcode, `approximated=True` → `DIFF_SEGMENT_APPROXIMATED` + `needs_review=True` + `HIGH` + `PARTIAL`)
- **Large Single-Edit Documents (`0%` coarse fallback):**
  - `3,000`-token structured clause (1 edit): **`0.2544s`**, `approximated=False`, `processing_status="COMPLETE"` (previously rejected HTTP 422!).
  - `20,000`-token Phase A document (1 edit): **`0.0390s`**, `approximated=False`, `opcodes=1`.
- **F-14 Digit-Run ReDoS (`runs/audit-p02-after-m9-staging.txt`):** `2k=0.00s`, `4k=0.01s`, `8k=0.01s` (previously `33.5s`).
- **A-N7 Combining-Mark DoS (`tests/test_production_hardening.py`):** `40,000` combining marks rejected HTTP 422 `INVALID_TEXT_COMBINING_RUN` in `< 0.5s` (previously `13.9s`).
- **PDF Resource-Bomb Calibration (`runs/sec-f15-2b-calibration.json`):** `94p / 497,908` chars extract HTTP 200 (`18.965s`); `2x94p` structured peak `113.2 MiB` (`2048 MiB` probe) / `111.26 MiB` (`768 MiB` prod cap `OK`, `recommended = 768 MiB == configured`); `2x48p` structured HTTP 200 (`21.413s`); all 4 DoS bombs (`v1a`, `v2a`, `v3`, `isb2`) rejected with `PDFResourceLimitError < 128 MiB`.

---

## 6. Baseline P0.2 Audit Resolution Verification (`runs/audit-p02-after-m9-staging.txt`)
- All reproduced baseline defects (`F-01A/B`, `F-02`, `F-03A/B/C`, `F-04`, `F-05`, `F-06A/C`, `F-07.1..5`, `F-08`, `F-09`, `F-10`, `F-11`, `F-12` UI/export, `F-13`, `F-14`, `F-15.2A/B`, `F-16`, `F-17`, `F-18`, `F-19`, `F-20`, `F-21A`, `F-22`, `F-23.3`, `P1-NOSPACE`, `P2-LABEL`, `A-N7`) are verified resolved by automated unit/integration tests and live reproduction (`exit 0`).

---

## 7. Formal Safety Invariants (`S1`–`S8`) & Property-Based Verification
- `tests/test_safety_invariants.py`: **100% PASSED** (S1 negation preservation, S2 non-escalation of `change_guard`, S3 incomplete/approximated → `needs_review=True` & `PARTIAL`, S4 deterministic canonical serialization, S5 programmatic backend↔frontend warning-code sync across all new M4–M9 warning codes, S6 raw offset exactness, S7 reversal symmetry, S8 global risk preservation across M3, M5, M7 `I-M7-1`, M8 `I-M8-1`, M9 `N4-1`).
- Randomized & differential oracles executed:
  - `M3`: `370`-layout shifted duplicate sweep + `636+` float-tie matrices = `0` crossings.
  - `M6`: `500`-part subtree `Counter` exactness (`0` mismatches), 3-way pruning parity across `200` random pairs + `26` dev cases (`100%` bit-exact), `20,000`-permutation Fenwick LIS (`0` mismatches).
  - `M9`: `1,000`-case randomized `F-20` entity-delta reversal symmetry (`0/1,000` asymmetries on BOTH exact and changed entities).

---

## 8. Test Suite Verification Coverage (All 10 Master §12 Categories)
- **Backend pytest (`aedd/staging-m3-m9` @ `b7e892d`):** **`1,602 passed, 0 failed`** in `176.81s` (`RAM Free: 14.96 GiB`).
- **Frontend (`C:\Users\Admin\contract-diff-staging\frontend`):** **`40 passed, 0 failed`** (`8/8` Vitest files, `6.52s`), `tsc -b` (`0` errors), `oxlint src` (`0` warnings/errors), `vite build` (`2,138` modules, `2.11s`).
- **Live Headless Chrome Responsive Layout (`390px..1440px`) & Browser E2E (`runs/m9-responsive-e2e-chrome.json`):** Verified built staging frontend + live FastAPI server across `390x844`, `768x1024`, `1024x768`, `1440x900` — `0 px` horizontal overflow across Overview/Form/Results views, `0` uncaught `page_errors`, `0` failed API calls, verified HTML report export download (CSP meta + full content), and blank PDF live E2E (`summary_visible=true`, `export_visible=true`, `alert_count=1`).
- **Adversarial Pre-Gate-6 Invariant Probes (`runs/adversarial-probes-m3-m9-staging.txt`):** **`23/23` PASSED (`0` failures)** across `M3`–`M9`, `I-M7-1`, `I-M8-1` Parts 1 & 2, `M9-1`/`N4-1`, `F-18`/`N4-9`, `A-N7`, `F-09`, and zero raised limits vs `07d9d2d`.
- **Phase A API Backward Compatibility:** **`14/14`** endpoints exact status + SHA-256 body match vs `4cb6259`.
- **Categories Covered:** Unit, Integration, HTTP/PDF E2E, Regression, Property-based (`F-20`, `H3a8`, `M3`, `M6`), Differential (`M6` pruning, `M6` Fenwick LIS), Performance (`M6`/`M9` benchmarks), Stress (`M9-4` 40p PDF, `dev_over_budget`, `F-21A`), Security (`SEC-F15.2-A/B`, `F-17`, `F-18`, `A-N7`, XSS/CSP), Adversarial (`V1–V4` PDF bombs, `F-16` alternating tokens, `M9-1` swapped-negation forced fallback, `I-M7-1`, `I-M8-1`).

---

## 9. Security, Privacy & Hardening Audit (`runs/security-audit-m9-staging.json`)
- **Secret scan:** `0` hits across all tracked source files.
- **Frontend XSS sink scan:** `0` hits (`dangerouslySetInnerHTML`, `innerHTML`, `outerHTML`, `document.write`, `eval`, `new Function`).
- **Backend dangerous primitive scan:** `0` hits (`shell=True`, `os.system`, `eval`, `exec`).
- **Route filename sanitization (`F-18` / `N4-9`):** **`3/3` upload routes** (`documents.py`, `comparisons.py`, `structured.py`) now use shared `safe_filename()`.
- **CSP & HTTP hardening:** `Content-Security-Policy`, `no-referrer`, `object-src 'none'`, `base-uri 'none'`, `MAX_REQUEST_BODY_BYTES`, `RequestValidationError` input stripping, lifespan `sweep_stale_worker_temp_dirs` (refusing Windows junctions & symlinks), `escapeHtml` + exported HTML CSP + `MAX_B3_HTML_BYTES = 4 MiB` + deferred `URL.revokeObjectURL`.
- **Dependency inventory (honest disclosure):** `74` Python packages in local `.venv` and `frontend/package-lock.json` present; `pip-audit` is not installed in local `.venv` and online advisory DB lookup (`pip-audit` / `npm audit`) must be run in CI with network access.

---

## 10. Frozen Baseline & Holdout Pilot Integrity
- `C:\Users\Admin\contract-diff` (`phase-a-hardening`) & `aedd/integration`: both verified at **`07d9d2d2d7b6b5b1e3d467c5208dbfc512603553`** (zero unapproved code merged).
- Frozen pilot `output/`: `git diff 6dd3d8c -- output` empty; git tree OID `6dd3d8c:output == HEAD:output == 8f7f122516be0328ca3d8b1e8e9e7e7804e572bb`; `372` files preserved.
- Frozen review worktrees: `14/14` locked specs, `10/10` `SEC-F15.2-B` files (`contract-diff-aedd`), and `23/23` `M2` files (`contract-diff-m2`) verified **0 mismatches**.

---

## 11. Explicit Support Matrix & Honest Known Limitations
- Documented in `README.md` (`Phases 1–7 Support Matrix & Operational Boundaries`) and `.orchestration/known-issues.md`:
  - **Supported:** Digital Vietnamese legal contracts (UTF-8 text & digital PDFs `<= 100` pages / `<= 500,000` chars), clause/article renumbering/moves/splits/merges/M:N (`k <= 4`), pipe/tab/aligned regular tables (`<= 4,000` cells), conservative number/negation/date safety net (`DEC-SAFE-20261201`), Phase A exact API compatibility.
  - **Conditionally Supported (conservative review warnings):** Scanned/OCR PDFs (quality warnings), irregular/merged-cell tables (`REFUSED_IRREGULAR` → whole-line safety floor), step-capped adversarial diff inputs (`DIFF_SEGMENT_APPROXIMATED` → `HIGH` + `PARTIAL`), compound scales (`1 tỷ 500 triệu`), prefix currencies (`$100`), full-width digits.
  - **Out of Scope / Explicitly Documented Residuals:** Standalone unit swaps (`ba ngày → ba tuần`) or comparator flips without numeric/negation tokens (`A-N3`); standalone deletion of uncontextualized `một`/`năm` (`H6-6`); zero-width chars inside sign tokens (`-\u200b73`); single-page `> 200k` decoded chars (`N-B2`); `/XRef`/`/ObjStm`/`bfrange` CMap residuals contained by Layer A OS memory cap + timeout; baseline `pdfplumber` single-thread CPU throughput (`~27k chars/s`, so `2 × 498k` char PDFs exceed unmodified 30s timeout while `2 × 48p` passes in `21.4s`); offline CVE DB check pending online CI.

---

## 12. Quality Gates Matrix (Master §13 — Honest Status)
- **Gates 1–5, 7–11 (Design, Implementation, Unit/Integration/Property/Differential/Security/Compat/Harness/Frozen Pilot):** **LOCALLY VERIFIED PASSED** on `aedd/staging-m3-m9` (`b7e892d`).
- **Gate 6 (Independent Code Review — `SEC-F15.2-B`, `M2`, `M3`–`M9`):** **`PENDING_EXTERNAL_REVIEW`** (`MODE_B = MANUAL_HANDOFF`; NEVER self-approved).
- **Gate 12 (Final Integration, Combined Post-Merge Regression & Demo Fast-Forward):** **`BLOCKED_ON_GATE6`**.

---

## 13. Reproducible Artifact & Commit Manifest
- Integrated base: `07d9d2d2d7b6b5b1e3d467c5208dbfc512603553`
- Staging branch `aedd/staging-m3-m9` (`C:\Users\Admin\contract-diff-staging`): `29003cc` (`SEC-B` base) → `7dfa69d` (`M2` base) → `f1df8bb` (`M3`) → `416a333` (`M4`) → `7779a82` (`M5`) → `4dbd6c9` (`M6`) → `4cb7ae5` (`M7`) → `7ded9f6` (`M8`) → `b7e892d` (`M9`).
- Evidence files in `C:\Users\Admin\contract-diff-aedd\.orchestration\runs\`:
  - `sec-f15-2b-calibration.json`, `after-sec15b-verify-final.json`, `after-m2-verify.json`
  - `after-m3-staging-verify.json` through `after-m9-staging-verify.json`
  - `m9-hardening-benchmarks.json`, `b3v2-extended-dev-scoring-m9.json`, `security-audit-m9-staging.json`, `audit-p02-after-m9-staging.txt`
- Full SHA-256 file manifests: `prompts/CODEX-SEC15B-M2-REVIEW-PACKAGE.md` (33 files) & `prompts/CODEX-CLAUDE-M3-M9-STAGING-REVIEW-PACKAGE.md` (51 files).

---

## 14. Exact Steps to Final Acceptance (Post-Review)
1. Execute external Mode B Gate 6 reviews:
   - `prompts/CODEX-SEC15B-M2-REVIEW-PACKAGE.md` → `reviews/SEC15B-M2-R-codex.md`
   - `prompts/CODEX-CLAUDE-M3-M9-STAGING-REVIEW-PACKAGE.md` → `reviews/M3-M9-STAGING-R-independent.md`
2. Resolve any `CHANGES_REQUIRED` findings (if any) and re-verify.
3. Integrate approved commits sequentially onto `aedd/integration` (`SEC-F15.2-B` → `M2` → `M3` → `M4` → `M5` → `M6` → `M7` → `M8` → `M9`), run final combined regression + frontend build + live HTTP/UI smoke test, fast-forward `C:\Users\Admin\contract-diff` (`phase-a-hardening`, no remote push), clean up staging/feature worktrees, and promote this draft to final `FINAL-EVIDENCE-REPORT.md`.
