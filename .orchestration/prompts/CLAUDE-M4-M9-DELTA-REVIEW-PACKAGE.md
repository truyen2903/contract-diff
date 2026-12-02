# Claude Code Focused Delta Gate 6 Re-Review Package (R2) — `M4` (`F-M4-1`), `M9` (`F-M9-1`) & Cross-Milestone Seam (`aedd/staging-m3-m9`)

- **Status:** `READY_FOR_FOCUSED_DELTA_GATE6_RE_REVIEW` (`DEC-DELTA-REVIEW-20261201`)
- **Date:** `2026-12-02`
- **Execution Mode:** `MODE_B = MANUAL_HANDOFF`
- **Prior Review Report:** `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\M3-M9-STAGING-R-independent.md`
  - **Prior Verdicts ALREADY `APPROVED` (Standing — ZERO core files touched):** `VERDICT_M3: APPROVED`, `VERDICT_M5: APPROVED`, `VERDICT_M6: APPROVED`, `VERDICT_M7: APPROVED`, `VERDICT_M8: APPROVED`.
  - **Prior Verdicts Re-Reviewed Here:** `VERDICT_M4: CHANGES_REQUIRED` (`F-M4-1` only), `VERDICT_M9: CHANGES_REQUIRED` (`F-M9-1` + prerequisite gate), `VERDICT_CROSS_MILESTONE_INTEGRATION: CHANGES_REQUIRED`.

---

## 0. Scope, Delta Governance & Strict Write Boundary
- **Reviewer:** Claude Code (strictly independent of Antigravity, who implemented the R2 fixes on `aedd/staging-m3-m9`).
- **Focused Delta Scope (`DEC-DELTA-REVIEW-20261201` + R1 Report §8):**
  1. Confirm via `git diff --name-only b7e892d..f85334b` that **ZERO** core files of already-approved milestones **`M3`, `M5`, `M6`, `M7`, `M8`** (outside the explicit `F-M9-1` `_diff_chunk_shifted` seam in `app/engines/table_diff.py` and `compact_alignment.py` named in R1 §8) were modified — so **`M3`, `M5`, `M6`, `M7`, `M8` approvals stand unchanged**.
  2. Audit **`F-M4-1`** (`M4`, Commit `2e7ff1b` + `_extract_page_fast(..., need_words=True)` in `ef62512`).
  3. Audit **`F-M9-1`** (`M9` & `M8×M9` seam, Commit `f85334b`, plus `N-B2` `README.md` disclosure & `frontend/index.html` favicon fix).
  4. Audit the **cross-milestone prerequisite sync seam** (Commit `ef62512` syncing verified `SEC-B1/B2` and `M2-B1/B2/B3` fixes cleanly onto `M3`–`M9` without regressing `M3` `F-03C` `money_spelled_raw`, `M8` `table_diffs`, or `M9` `F-17`/`MAX_B3_HTML_BYTES`). Note that prerequisite `SEC-F15.2-B` & `M2` R2 are independently re-reviewed by OpenAI Codex in `prompts/CODEX-SEC15B-M2-DELTA-REVIEW-PACKAGE.md` → `reviews/SEC15B-M2-R2-codex.md`; nothing merges to `aedd/integration` or `phase-a-hardening` until BOTH delta reports approve!
- **Isolated Worktree Under Re-Review:** `C:\Users\Admin\contract-diff-staging`, branch `aedd/staging-m3-m9`, clean committed `HEAD = f85334b4c26ee72a7b2144c65f082d847c05fdf0` (prior reviewed commit: `b7e892d4e58c0b4e862a264282e432785eed79db`).
- **Verified Clean Integrated Base:** `07d9d2d2d7b6b5b1e3d467c5208dbfc512603553` (`phase-a-hardening` & `aedd/integration` untouched; frozen pilot `output/` tree OID `8f7f122516be0328ca3d8b1e8e9e7e7804e572bb` untouched; all 14 locked specs verified byte-identical).
- **STRICT WRITE BOUNDARY:** Do **NOT** edit any source file, test file, spec, git index, or commit. Do **NOT** invoke external agents. Write **ONLY**:
  `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\M4-M9-R2-claude.md`

---

## 1. Exact Delta Commits (`b7e892d..f85334b` on `aedd/staging-m3-m9`)

| # | Commit SHA | Summary | Exact Files Changed |
|---|---|---|---|
| 1 | `ef62512d4b817225a4eab3dcdf144d1d23a1257b` | `staging(SEC15B+M2-R2): sync verified SEC-B1/B2 and M2-B1/B2/B3 fixes` | `app/core/worker.py`, `app/engines/compact_alignment.py`, `app/engines/similarity.py`, `app/extractors/pdf_extractor.py`, `app/schemas/alignment.py`, `frontend/src/App.tsx`, `frontend/src/components/DiffPane.tsx`, `frontend/src/evidence.ts`, `frontend/src/evidence.test.ts`, `frontend/src/report.ts`, `frontend/src/report.test.ts`, `tests/test_change_evidence.py`, `tests/test_pdf_dos_hardening.py` |
| 2 | `2e7ff1b1a04f9f0fe93260fc36c209bf6f9fcb87` | `staging(M4-R2): fix F-M4-1 O((W+L) log(W+L)) sweep-line page_line_words` | `app/extractors/pdf_extractor.py`, `tests/test_unified_document.py` |
| 3 | `f85334b4c26ee72a7b2144c65f082d847c05fdf0` | `staging(M9-R2): fix F-M9-1 table-aware prose product gate and N-B2 README disclosure` | `app/engines/table_diff.py`, `app/engines/compact_alignment.py`, `tests/test_production_hardening.py`, `README.md`, `frontend/index.html` |

### Proof of Non-Interference With Approved Milestones (`M3`, `M5`, `M6`, `M7`, `M8`)
All core files of already-approved milestones are **100% byte-identical to `b7e892d`** (`git diff b7e892d..f85334b` empty for all of):
`app/engines/assignment.py`, `app/engines/change_guard.py`, `app/engines/clause_aligner.py`, `app/engines/diff_router.py`, `app/engines/entity_delta.py`, `app/engines/entity_extractor.py`, `app/engines/relationship_recovery.py`, `app/engines/review_priority.py`, `app/engines/text_diff.py`, `app/parsers/contract_parser.py`, `app/parsers/sentence_splitter.py`, `tests/test_alignment_correctness.py`, `tests/test_diff_router.py`, `tests/test_pruning_differential.py`, `tests/test_relationship_recovery.py`, `tests/test_table_diff.py`.

---

## 2. Exact Finding-to-Fix Mapping

### 1. `F-M4-1` (MEDIUM — `page_line_words` $O(W \cdot L)$ CPU amplification) — FIXED (`2e7ff1b` + `ef62512`)
- **`app/extractors/pdf_extractor.py`:**
  - Replaced the nested `for w in words: for idx, box in box_entries:` loop in `page_line_words(line_boxes, words)` with an exact **`O((W + L) log(W + L))` vertical sweep-line using a min-heap** of active line boxes `(end_y, center_y, line_idx)`.
  - Preserves exact smallest-`idx` tie-breaking on equal vertical distances, handles overlapping and tall vertical boxes without quadratic degradation (dead boxes are popped immediately from the min-heap), and retains the exact memory-safe rule (compact `(text, x0, x1)` tuples retained ONLY on candidate multi-column lines; ordinary prose lines stay `None`).
  - `_extract_page_fast(page, need_layout=True, need_words=True)` extracts `raw_words` directly from lightweight `LTChar` dicts via `pdfplumber_utils.extract_words(chars, keep_blank_chars=False, use_text_flow=False)` (bit-exact parity verified on every page of `contract_old.pdf`/`contract_new.pdf`; automatic fallback whenever `extract_text`, `extract_text_lines`, or `extract_words` is monkeypatched on class or instance), avoiding slow `page.objects` rebuild.
- **`tests/test_unified_document.py` (`test_f_m4_1_page_line_words_subquadratic_and_2400_line_single_page_pdf`):**
  - Verifies exact tie-breaking & overlapping/tall-box parity against $O(W \cdot L)$ semantics.
  - Verifies N-doubling scaling (`1,250` lines / `16,250` words → `2,500` lines / `32,500` words): **`0.0249s → 0.0476s`** (`1.912×` doubling ratio, **`182.5×` faster** than old staging's `8.69s`!) and memory rule (`out[1:]` all `None`).
  - Verifies Claude's exact real PDF counterexample (single page, MediaBox `14400×14400`, 4 pt Helvetica, `2,400` lines × `16` words = `38,400` words, `136,820` chars): `extract_pdf_lines` finishes in **`2.388–3.066s`** and live HTTP `POST /api/v1/comparisons/structured/pdf` (`2 × 2,400` lines) returns **HTTP `200` in `7.963s`** (down from **504 timeout at `30.3s`**, and faster than base `07d9d2d`'s `9.9s`!), with `LINE_GEOMETRY_UNAVAILABLE` absent and `PDF_GEOMETRY` preserved.

### 2. `F-M9-1` (MEDIUM — Residual `product > MAX_DIFF_PAIR_WORK` gate in `table_diff.py`) — FIXED (`f85334b`)
- **`app/engines/table_diff.py` & `app/engines/compact_alignment.py`:**
  - Removed the legacy `if product > config.MAX_DIFF_PAIR_WORK:` gate and `budget.charge("diff_total", product)` from `_diff_chunk_shifted()`.
  - Routed all chunks (prose before grid, non-LIS gaps, modified stable rows, prose after grid) through `diff_words_with_anchors_and_meta(old_seg, new_seg, max_gap_steps=diff_max_gap_steps)`, charging actual `steps_used` via `budget.charge("diff_total", steps_used, "local diff")` and returning `(shifted, approximated)`.
  - Forwarded `diff_max_gap_steps=diff_max_gap_steps` from `compact_alignment.py:add_local_changes()` into `build_table_aware_word_changes()`, where `approximated == True` triggers `DIFF_SEGMENT_APPROXIMATED`, `TABLE_REQUIRES_MANUAL_REVIEW`, `needs_review=True`, `review_priority >= HIGH` (S8), and `routing_metadata.processing_status = "PARTIAL"` + `limitations`.
- **`tests/test_production_hardening.py` (`test_f_m9_1_table_aware_prose_no_product_gate_and_approx_safety`):**
  - Verifies `3,000`-token prose BEFORE paired PIPE table (1 prose edit + 1 table cell edit) → **`COMPLETE`**, `approximated=False`, AND live HTTP `/api/v1/comparisons/structured/text` **HTTP `200` in `1.897s`** (previously HTTP `422`).
  - Verifies paired PIPE table BEFORE `3,000`-token prose (1 prose edit) → **`COMPLETE`**, `approximated=False`.
  - Verifies `3,000`-token prose + paired PIPE table under `diff_max_gap_steps=1` → `DIFF_SEGMENT_APPROXIMATED`, `TABLE_REQUIRES_MANUAL_REVIEW`, `needs_review=True`, `review_priority >= HIGH`, `processing_status="PARTIAL"`.
  - Verifies `StructuredComparisonResponse.model_validate` (`validate_edits`) passes across all 4 table formats: no-space PIPE, spaced PIPE, TAB, and `PDF_GEOMETRY`.
- **Non-blocking R1 polish also closed:**
  - `N-4`: Re-ran `experiments.aedd.harness --repeat 3` at clean committed `HEAD` (`f85334b`, `dirty: false`, `27/27 ok`, `27/27 deterministic`) in `runs/after-m9-r2-staging-verify.json`.
  - `N-6`: Ran `experiments/check_phase_a_compat.py --revision 07d9d2d` explicitly against true base `07d9d2d` (`14/14` exact SHA-256 match).
  - `N-B2`: Disclosed single-page `200,000`-char `MAX_PDF_PAGE_DECODED_CHARS` cap in `README.md` Support Matrix.
  - Chrome E2E favicon 404: Added `<link rel="icon" href="data:," />` in `frontend/index.html` → `0` console errors across all 4 viewports (`390`/`768`/`1024`/`1440`) and blank-PDF E2E in `runs/m9-responsive-e2e-chrome.json`.

### 3. Cross-Milestone Sync Seam (`ef62512`)
- `app/engines/similarity.py`: Canonical `is_polarity_safe_format_only()` preserves M3 `F-03C` bounded unambiguous `money_spelled_raw` coverage alongside `M2-B1` polarity-safe residue verification.
- `app/core/worker.py`: Syncs `SEC-B1` fail-closed Windows Job Object & POSIX `RLIMIT_AS` containment while preserving all M9 `F-17` owner-marker temp-sweep safety logic.
- `frontend/src/{report.ts,components/DiffPane.tsx,App.tsx}`: Syncs `M2-B2` (`rowHasVisibleChange`, equal-`kappa` label-format highlight) while preserving M8 `table_diffs` rendering & M9 `MAX_B3_HTML_BYTES` + 60s deferred `revokeObjectURL`.

---

## 3. Exact Artifact Identity — All 18 Changed Files (`b7e892d..f85334b`) + 4 R2 Evidence Files

| File (`C:\Users\Admin\contract-diff-staging`) | Commit | SHA-256 at `f85334b` |
|---|---|---|
| `README.md` | `f85334b` | `5c7a93a788200f732dc16f971bc7bc0fb57230a916e724d94fb105f4d1b7bb94` |
| `app/core/worker.py` | `ef62512` | `8fe95c81de98cad09fa1f3a9c9c71caa739accc109b3e4edf0fcc2f63a7c20a0` |
| `app/engines/compact_alignment.py` | `ef62512`, `f85334b` | `2606da68c301ecdcfc104c59c23a270e24d25224f7f85e4359829c2cfda150e9` |
| `app/engines/similarity.py` | `ef62512` | `e10167eb0a20689a7d8203300360dde4e368fda97586323c31cd6f74f3bbcccf` |
| `app/engines/table_diff.py` | `f85334b` | `2428e962a66f4bc944869ab8086c51db01123f6e5931d3c441be0d8f914769c7` |
| `app/extractors/pdf_extractor.py` | `ef62512`, `2e7ff1b` | `8e48b980365ddd58a6f93ade7cace93e82cfc055603bc426efc162837f605e98` |
| `app/schemas/alignment.py` | `ef62512` | `893f18dd575dbc20c28a511f64b1727479e58e4834256e267039b8e5eea82b6a` |
| `frontend/index.html` | `f85334b` | `e5ba5db5480df980847cb203da5bac939bc69b657f9fbe766fc6542822f008c1` |
| `frontend/src/App.tsx` | `ef62512` | `70a44e3991f8ca7d163380610a80e8c74144657da24cc86436a7b3fab57b11d6` |
| `frontend/src/components/DiffPane.tsx` | `ef62512` | `445496ec087cf01ce7265aeb531f3076c203a29b06551261e94be5ba25164f14` |
| `frontend/src/evidence.ts` | `ef62512` | `41b5ef608cdca606767c5537058438f092a6e307730bec09969f3fd0c7888c2c` |
| `frontend/src/evidence.test.ts` | `ef62512` | `81f598c59271b230a1f96ba25700fdb34a63301f766a35174f9ddaae937af493` |
| `frontend/src/report.ts` | `ef62512` | `148792dbba5c34bb9d55808b7ffe8d5ffbd41582b9ace7fa60879401266cd74b` |
| `frontend/src/report.test.ts` | `ef62512` | `b8faefc2a89ddbbe237858703e26c98a6c8ba286227db85c5785294bc7f40a5f` |
| `tests/test_change_evidence.py` | `ef62512` | `49254c3206867e0c4649f8b3d229ece1457bf5409f0dcac76cca72517ea45ceb` |
| `tests/test_pdf_dos_hardening.py` | `ef62512` | `9cdb5dcc554501dc014ee907fe02fb9408d61d0418fa81cdeee016316bd7f864` |
| `tests/test_production_hardening.py` | `f85334b` | `086f22119e2211e308807fe3b91f2103bd4bab094df29ca78bdca85cb287bb83` |
| `tests/test_unified_document.py` | `2e7ff1b` | `f4ad653db9066fbbf1778b7d2fb320ddc6a1e6011751d74f221b468c63499e02` |

### R2 Evidence Artifacts (`C:\Users\Admin\contract-diff-aedd\.orchestration\runs\`)
| Artifact | SHA-256 |
|---|---|
| `after-m9-r2-staging-verify.json` (`git.commit=f85334b`, `dirty=false`, `27/27 ok & det`) | `34190a993d18c64b4937f77c346f59ed75b30595ea8bad152f2c73c2e3275b4b` |
| `r2-delta-benchmarks.json` (`2x2400L HTTP 200 in 7.963s`; `3k+table HTTP 200 in 1.897s`) | `bdc7597c4fa7605da68f16e8d5968e5d272a28f26ba5bb89343a725290fdf694` |
| `m9-responsive-e2e-chrome.json` (`staging_head=f85334b`, 4 viewports `0px` overflow, `0` console errors) | `9fcd0e45ad44cdb1eb0ec621e2ef633fa58e8b75d78f253664b843c0938aa92f` |
| `security-audit-m9-r2-staging.json` (`14/14` specs, `07d9d2d` & frozen `output/` untouched) | `c8155fded042a227b1f6159b631cee022b03a4e681e5481bb23145b188771ce9` |

---

## 4. Orchestrator Full Combined Verification Summary at `f85334b`
- **Full combined backend pytest:** **`1,609 passed, 1 skipped, 0 failed`** (`159.85s`; 1 skipped = POSIX-only `RLIMIT_AS` subprocess path on Windows, unit-tested separately via mocked `worker_main`).
- **Phase A compatibility vs true base `--revision 07d9d2d`:** **`14/14` exact SHA-256 match**.
- **AEDD harness `--repeat 3` at clean `HEAD` `f85334b` (`dirty: false`):** **`27/27 ok`, `27/27 deterministic`**.
- **Frontend full verification:** **`42/42` Vitest (`8/8` files)**, **`tsc -b` (`0` errors)**, **`oxlint` (`0` warnings/errors)**, **`vite build` (`3.10s`)**.
- **Live Headless Chrome Responsive E2E (`f85334b`):** `390×844`, `768×1024`, `1024×768`, `1440×900` all `0px` overflow, `export_html_verified=true`, **`0` console errors**, **`0` page errors**, **`0` failed requests**, blank PDF E2E PASS.

---

## 5. Required Output Format & Exact Verdict Lines
Write your focused delta re-review report ONLY to:
`C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\M4-M9-R2-claude.md`

Include:
1. Verification of `git diff --name-only b7e892d..f85334b` and exact SHA-256 hash matches for the 18 delta files (confirming `M3`, `M5`, `M6`, `M7`, `M8` core files are untouched so prior approvals stand).
2. Explicit closure status (`CLOSED` / `OPEN`) for **`F-M4-1`** and **`F-M9-1`**, plus verification of the `M8×M9` and prerequisite sync seams with independent execution evidence.
3. Exact standalone verdict lines:
   - `VERDICT_M4: APPROVED` (or `CHANGES_REQUIRED`)
   - `VERDICT_M9: APPROVED` (or `CHANGES_REQUIRED`)
   - `VERDICT_CROSS_MILESTONE_INTEGRATION: APPROVED` (or `CHANGES_REQUIRED`; conditional on Codex's `SEC15B-M2-R2-codex.md` approval for merge)
4. Confirmation line stating whether prior R1 approvals (`M3`, `M5`, `M6`, `M7`, `M8`) stand.
5. End the file with `AEDD-DONE`.
