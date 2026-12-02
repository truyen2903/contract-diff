# OpenAI Codex Focused Delta Gate 6 Re-Review Package (R2) — `SEC-F15.2-B` & `M2` (`P2.a`)

- **Status:** `READY_FOR_FOCUSED_DELTA_GATE6_RE_REVIEW` (`DEC-DELTA-REVIEW-20261201`)
- **Date:** `2026-12-02`
- **Execution Mode:** `MODE_B = MANUAL_HANDOFF`
- **Prior Review Report:** `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\SEC15B-M2-R-codex.md` (R1 verdicts: `VERDICT_SEC15B: CHANGES_REQUIRED` [`SEC-B1`, `SEC-B2`], `VERDICT_M2: CHANGES_REQUIRED` [`M2-B1`, `M2-B2`, `M2-B3`])

---

## 0. Scope, Delta Governance & Strict Write Boundary
- **Reviewer:** OpenAI Codex (independent of Antigravity, who implemented the R2 fixes).
- **Focused Delta Scope (`DEC-DELTA-REVIEW-20261201`):** Audit ONLY the closure of R1 findings **`SEC-B1`**, **`SEC-B2`**, **`M2-B1`**, **`M2-B2`**, **`M2-B3`**, their regression tests, and any affected invariants/seams. Do **NOT** re-open already-passed R1 criteria unless a new regression is reproduced.
- **Verified Clean Base Commit:** `07d9d2d2d7b6b5b1e3d467c5208dbfc512603553` (`H3a8 + SEC-F15.2-A`, Gate 6 APPROVED; `phase-a-hardening` & `aedd/integration` remain untouched at `07d9d2d`).
- **Isolated Worktrees Under Re-Review:**
  - **Part 1 (`SEC-F15.2-B` R2):** `C:\Users\Admin\contract-diff-aedd`, branch `aedd/sec-f15-2b` (`3` code/test files + `3` calibration/harness artifacts updated; `5` other files byte-identical to R1).
  - **Part 2 (`M2` / `P2.a` R2):** `C:\Users\Admin\contract-diff-m2`, branch `aedd/m2-p2a` (`10` code/test files + `1` harness artifact updated; `13` other files byte-identical to R1; clean binary `git apply --check` exit `0` on top of R2 `SEC-F15.2-B`).
- **Authoritative Locked Specifications (Unchanged, Byte-Identical):**
  - `C:\Users\Admin\contract-diff-aedd\.orchestration\specs\SEC-F15-2B-pdf-dos-hardening-spec.md` (`e7c052d74c80`, plus `I-SB-1`, `I-SB-2`, `I-SB-3`)
  - `C:\Users\Admin\contract-diff-aedd\.orchestration\specs\SHARED-DATA-MODEL.md` (`7e3308682434`, plus `DEC-M2-LABEL-SPAN-20261201`)
  - `C:\Users\Admin\contract-diff-aedd\.orchestration\specs\M2-P2a-spec.md` (`e25406e79bf5`, plus `N4-2`)
- **STRICT WRITE BOUNDARY:** Do **NOT** edit any source file, test file, spec, git index, or commit. Do **NOT** invoke external agents. Write **ONLY**:
  `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\SEC15B-M2-R2-codex.md`
  Never touch `C:\Users\Admin\contract-diff` or frozen pilot `output/`.

---

## 1. Exact Finding-to-Fix Mapping

### Part 1 — `SEC-F15.2-B` (`C:\Users\Admin\contract-diff-aedd`, branch `aedd/sec-f15-2b`)
1. **`SEC-B1` (HIGH — Fail-closed OS memory containment) — FIXED:**
   - `app/core/worker.py`:
     - **Windows:** `require_win_job = sys.platform == "win32" and bool(effective_mem_limit)`. If `_create_windows_job` returns `None`, closes pipes and raises `RuntimeError` (`WorkerCrashedError` → HTTP `500`) **before** `process.start()`. If `_assign_windows_job` returns `False`, closes `ready_write` **without** sending `b"1"` and raises `RuntimeError` (`finally` kills/reaps worker, closes `job_handle`, cleans temp dir, releases `worker_slots`).
     - **POSIX:** In `worker_main()`, if `resource.setrlimit(RLIMIT_AS)` raises `(OSError, ValueError, ImportError)`, sends `("failed", None)` and returns **immediately before opening `job_path`**.
   - `tests/test_pdf_dos_hardening.py`: Added `test_sec_b1_windows_job_create_failure_fails_closed`, `test_sec_b1_windows_job_assign_failure_fails_closed`, and `test_sec_b1_posix_rlimit_as_failure_fails_closed` (asserting worker never executes untrusted job payload and slots/handles clean up).
2. **`SEC-B2` (HIGH — Valid `2 × 94p` near-500k structured PDF `< 30s`, `< 2.0s` DoS/image-control timing bounds, and V2b `bfrange` CMap containment) — FIXED:**
   - `app/extractors/pdf_extractor.py`:
     - Added `_fast_prescan_stream_ops()` (C-level regex pre-scanner skipping comments, non-nested `(...)` strings, `<...>` hex strings, dicts, names, and numbers; safely defers to exact `PDFContentParser` on nested `(` or inline image `BI` — zero false positives) inside `_BudgetedPageInterpreter.execute()`. Cut `re n × 110k` / `re × 110k` / `re f × 100k` operator bombs from `2.4–3.8s` to **`0.156–0.255s`**!
     - Added `_extract_page_fast(page, *, need_layout)` reading `LTChar`/`LTImage` directly from `page.layout` into `pdfplumber_utils.chars_to_textmap` (skipping `pdfplumber`'s 35-key `process_object` / 1M `resolve_all` overhead while automatically falling back when `Page.extract_text` or `Page.extract_text_lines` is monkeypatched on class or instance, or on mock pages). Verified bit-exact parity on `contract_old.pdf`/`contract_new.pdf`; cut 94-page extraction from `14.42s` to **`6.25s`**!
   - `tests/test_pdf_dos_hardening.py`:
     - Tightened ALL timing assertions to locked **`< 2.0s`** (`image_heavy`, `v1a_nested_flate`, `v1a_rle`, `v2a_tounicode`, all 3 `v3` vector operator bombs, `v3` deep & shallow-wide XObjects).
     - Upgraded `_build_tounicode_bfrange_bomb()` to a genuine 1,347-byte 3-byte non-overlapping 48-range `bfrange` CMap (`> 3M` dict entries, `> 250 MiB`), and made `test_v2b_bfrange_cmap_residual_contained_by_layer_a` **unconditionally** assert `with pytest.raises(PDFResourceLimitError):`!
     - Added `test_sec_b2_valid_near_500k_structured_pdf_passes_http_200_under_production_limits`: live unmodified `POST /api/v1/comparisons/structured/pdf` on **`2 × 94p` (`497,908` chars EACH)** passes **HTTP `200`** in `~17–21s < 30.0s` under unmodified `768 MiB` cap!
   - `.orchestration/repro/calibrate_sec15b_memory.py` + `.orchestration/runs/sec-f15-2b-calibration.json`: Removed the 180s timeout override — runs unmodified `compare_structured_pdf_files` AND live HTTP `/api/v1/comparisons/structured/pdf` on `2 × 94p` (`497,908` chars EACH) under **100% unmodified `30.0s / 768 MiB`**.
   - *(Non-blocking `N-B2` note: single-page `200,000`-char `MAX_PDF_PAGE_DECODED_CHARS` boundary disclosure added to `README.md` Support Matrix in staging `f85334b`.)*

### Part 2 — `M2` (`P2.a`, `C:\Users\Admin\contract-diff-m2`, branch `aedd/m2-p2a`)
3. **`M2-B1` (HIGH — `b3-v2` validator accepts forged `FORMAT_CHANGED`) — FIXED:**
   - `app/engines/similarity.py`: Extracted ONE canonical predicate `is_polarity_safe_format_only()`, `BENIGN_FORMAT_PUNCT`, and `CHANGE_GUARD_WARNING_CODES`, shared verbatim by BOTH producer (`app/engines/compact_alignment.py`) and schema validator (`app/schemas/alignment.py:_validate_v2_truth_table` for both `MODIFIED` and `MOVED_AND_MODIFIED`).
   - Rejects forged `FORMAT_CHANGED` on changed values, accounting parens/signs, guard warnings (`UNEXPLAINED_NUMBER_CHANGE`/`UNEXPLAINED_NEGATION_CHANGE`), empty `entity_deltas`, or non-format prose residue while preserving `b3-v1` untouched.
   - `tests/test_change_evidence.py`: Added `test_m2_b1_schema_rejects_forged_format_changed` covering all 4 counterexamples (changed amount, accounting parens, empty deltas, mixed prose+format residue, and `MOVED_AND_MODIFIED`).
4. **`M2-B2` (MEDIUM — Real equal-`kappa` label-format edit `Điều 2 → ĐIỀU 2` hidden from HTML report & UI) — FIXED:**
   - `frontend/src/evidence.ts`: Exported `rowHasVisibleChange(row)` (`row.category !== 'UNCHANGED' || (row.change_types?.length ?? 0) > 0`), and extended `buildEvidenceSegments(..., oppositeNode = null)` / `renderEvidenceHtml(..., oppositeNode = null)` to project a `format` mark on `node.number_span` for equal-`kappa` label-format edits **without** inventing a non-null `label_change`.
   - `frontend/src/report.ts`, `frontend/src/components/DiffPane.tsx`, `frontend/src/App.tsx`: Wired `rowHasVisibleChange` into `buildHtmlReport` (`rows`, `changedCount`, `typeNote`) and `App.tsx:summarize`, and passed `oppositeNode` in both `DiffPane` and `report.ts`.
   - `frontend/src/evidence.test.ts` & `frontend/src/report.test.ts`: Added exact `M2-B2` tests for `Điều 2 → ĐIỀU 2` (`UNCHANGED` + `["FORMAT_CHANGED"]`, `label_change: null`).
5. **`M2-B3` (MEDIUM — `SDM-1` invariant 4 accepts zero-width `TABLE_CELL_CHANGE` on non-empty cells) — FIXED:**
   - `app/schemas/alignment.py:_validate_relations`: Enforced `SDM-1` invariant 4 on `TABLE_CELL_CHANGE` — validates `cell_ref` indices (`table_index`, matching `row_grid.row_index`, matching `cell_obj.col_index`, inspecting `TableGridCell.span`); permits `ev.span.start == ev.span.end` **ONLY** when `cell_ref` resolves to a validated genuinely empty cell in `node.table_grids` whose span contains `ev.span.start`.
   - `tests/test_change_evidence.py`: Added `test_m2_b3_sdm1_table_cell_change_zero_width_allowed_only_for_empty_cell` covering non-empty cell rejection, missing `cell_ref` rejection, out-of-range index rejection, and valid empty-cell acceptance.

---

## 2. Exact Artifact Identity (R2 Verified SHA-256 Hashes)

### Part 1 — `SEC-F15.2-B` R2 (`C:\Users\Admin\contract-diff-aedd`, branch `aedd/sec-f15-2b`)
| File | R2 Delta? | SHA-256 |
|---|---|---|
| `app/core/config.py` | Unchanged vs R1 | `5613e3af094af8024c1afafebbd304124f320ac70d5e1e6c9a90ebed27b74c27` |
| `app/core/jobs.py` | Unchanged vs R1 | `13656e9afa440b2a1544a728c0bace254d184d807231fbe4e56ce0e9ecd5f064` |
| `app/core/worker.py` | **CHANGED (SEC-B1)** | `76c862df5c4fc64847f2546ad2cb2470c8672648923c39fe1e73c0a2f1b756bf` |
| `app/extractors/pdf_extractor.py` | **CHANGED (SEC-B2)** | `cb6fba10ee9377edcd0c33e80aaeda6ea5a77ab9f71d5259f0dbbcfa62926d5e` |
| `app/services/comparison_service.py` | Unchanged vs R1 | `aa6c9a0c9c3c747f19abffab27a80ec1cd86b998d5048c029d1d2c125fe07746` |
| `app/services/document_service.py` | Unchanged vs R1 | `7003f671ac1412d6bb0c068bc055b86be4019e57bfca77a0773f63d67314f425` |
| `app/services/structured_comparison_service.py` | Unchanged vs R1 | `8a444c752add3b80eccba6119ec306a030b42263ce99009b064dc310c699d147` |
| `tests/test_pdf_dos_hardening.py` | **CHANGED (SEC-B1/B2)** | `9cdb5dcc554501dc014ee907fe02fb9408d61d0418fa81cdeee016316bd7f864` |
| `.orchestration/repro/calibrate_sec15b_memory.py` | **CHANGED (SEC-B2)** | `733c0b333246c007909fdd9570a272411ba8902921fcdd1abeb5ccdff0cf9007` |
| `.orchestration/runs/sec-f15-2b-calibration.json` | **UPDATED (R2)** | `c321dd4ecac1fe170d43255c8552cfa94b80e9aca290ed0398c852a9edb25fb4` |
| `.orchestration/runs/after-sec15b-r2-verify.json` | **NEW (R2)** | `2bf0682badd1ae9898455381b591297e8ebcd9387ff45d8a7eef274df412daf1` |

### Part 2 — `M2` (`P2.a`) R2 (`C:\Users\Admin\contract-diff-m2`, branch `aedd/m2-p2a`)
| File | R2 Delta? | SHA-256 |
|---|---|---|
| `app/api/routes/structured.py` | Unchanged vs R1 | `1aa178acd64357266c335316a0a904339bd94f32eaf9dd2c1c064d81ab27962d` |
| `app/core/jobs.py` | Unchanged vs R1 | `b367a76eafaf76e8123dc9be2f1d47de36c732c8e2f0b97bf9bf64142a3be070` |
| `app/engines/clause_aligner.py` | Unchanged vs R1 | `eb636c17d4d5907f23dc1d6273d6d6dba4a6af833f2dc792f197275ae2e30f6a` |
| `app/engines/compact_alignment.py` | **CHANGED (M2-B1)** | `ab27edc6269d511481550af33afed1abe7c05074fd722b72f55270a9807f180f` |
| `app/engines/entity_delta.py` | Unchanged vs R1 | `cc27cc57de9f5df65a2b88960c5f3aded32836551e97b1daea3299787fd06009` |
| `app/engines/entity_extractor.py` | Unchanged vs R1 | `5215eaedcf75ac565a57e7548d4d015a95b4acd6cb5ac9a2ddca115a9c0c2480` |
| `app/engines/similarity.py` | **CHANGED (M2-B1)** | `57d68516a4c89b7ec7d150223d6118a90972f18f4f18ce1e564198164c93ab0b` |
| `app/engines/text_diff.py` | Unchanged vs R1 | `f82c004ed6b6edb06c67a516d6e49300aac58accc92aa70eb6906ab5543c1cab` |
| `app/schemas/alignment.py` | **CHANGED (M2-B1/B3)** | `65c0c93f8bc5fade9b42be43b52114d00ae904e0b50f93f936357f3315bf703e` |
| `frontend/src/App.tsx` | **CHANGED (M2-B2)** | `f5a3c74608cc70fd496fdc3c6ac23ce1ce812ac6812db6f7ccded8b389f09ab9` |
| `frontend/src/api.ts` | Unchanged vs R1 | `5dc247100ee45678f08e81e58c58f531dcc98322d8984418465e095a41993256` |
| `frontend/src/components/DiffPane.tsx` | **CHANGED (M2-B2)** | `c84dd6805da83ae4702294c02ccb985d6e76932a53d8f931ff31b3c442016346` |
| `frontend/src/evidence.ts` | **CHANGED (M2-B2)** | `41b5ef608cdca606767c5537058438f092a6e307730bec09969f3fd0c7888c2c` |
| `frontend/src/evidence.test.ts` | **CHANGED (M2-B2)** | `81f598c59271b230a1f96ba25700fdb34a63301f766a35174f9ddaae937af493` |
| `frontend/src/index.css` | Unchanged vs R1 | `2bc33aac8f14c9d1fa090708a2c4f4cf63f7dd01f33574b61f1c1caa8440b950` |
| `frontend/src/report.ts` | **CHANGED (M2-B2)** | `258285b28113626be0c611eddff92e14570f53bc96850bbbe12abc71f7583d7f` |
| `frontend/src/report.test.ts` | **CHANGED (M2-B2)** | `70e7893de4669f5c63a636dcb49c7617ee0e1ba4a5d655cb6848abcaa4d152ef` |
| `frontend/src/semanticStage.test.tsx` | Unchanged vs R1 | `c0a404de4eb9737980f856f71b76f6507fd0af1256b5ffe30b391ba09d0ae057` |
| `frontend/src/types.ts` | Unchanged vs R1 | `9d07049a870da67c8e240d8354e28e710a45b75ab295ffe844b36c96f5a921d7` |
| `tests/fixtures/b3_v2_m2_frozen.json` | Unchanged vs R1 | `cd46d486eb8d3235815adb5ac757e507b9a69be326df47ca96f2d8fb9b71ea14` |
| `tests/test_change_evidence.py` | **CHANGED (M2-B1/B3)** | `49254c3206867e0c4649f8b3d229ece1457bf5409f0dcac76cca72517ea45ceb` |
| `tests/test_comparisons_api.py` | Unchanged vs R1 | `35c3d6c0b5dd9e6ae8f212b626263745541326b96e582aa087d8d8286678afc3` |
| `tests/test_structured_jobs.py` | Unchanged vs R1 | `50162647ab082a5844e66f80bd66b63a80233dd3c85b46b07a87d70193d675f2` |
| `.orchestration/runs/after-m2-r2-verify.json` | **NEW (R2)** | `c0fd5eed2b9e06da1701a0547233f4b39d6f27d1e78db348de9281b4030eebda` |

---

## 3. Orchestrator R2 Verification Evidence (Re-Verify Independently)

### Part 1 — `SEC-F15.2-B` R2 (`C:\Users\Admin\contract-diff-aedd`)
- **Full backend pytest:** **`1,514 passed, 0 failed`** (`143.50s`), including all new `SEC-B1` fail-closed tests, all tightened `< 2.0s` DoS/image-control tests, unconditional V2b `bfrange` `PDFResourceLimitError`, and live HTTP `200` on `2 × 94p` near-500k structured PDF.
- **Unmodified Production Calibration (`runs/sec-f15-2b-calibration.json`, `unmodified_production_limits: true` — `30.0s / 768 MiB / 100p / 500k`):**
  - `extract_500k_http_200_e2e`: **HTTP `200` in `10.336s`**.
  - `structured_2x493k_probe_2048mib`: **`OK` in `18.075s`**, peak **`111.05 MiB`**.
  - `structured_2x493k_under_prod_cap`: **`OK` in `18.445s`**, peak **`110.66 MiB`**.
  - Live HTTP `/api/v1/comparisons/structured/pdf` (`2 × 94p`, `497,908` chars each): **HTTP `200` in `21.425s`** (`1,060,936 B`).
  - `image_heavy`: `OK` in **`1.467s`** (`58.68 MiB`); `v1a`: **`1.804s`**; `v2a`: **`1.860s`**; `v3_nonpainting_110k_ops`: **`1.909s`**; `recommended = 768 MiB == configured`.
- **Phase A API compat vs `07d9d2d`:** **`14/14` exact SHA-256 match**.
- **AEDD harness `--repeat 3`:** **`27/27` PASS** (`runs/after-sec15b-r2-verify.json`).

### Part 2 — `M2` (`P2.a`) R2 (`C:\Users\Admin\contract-diff-m2`)
- **Full backend pytest:** **`1,522 passed, 0 failed`** (`124.00s`), including `test_m2_b1_schema_rejects_forged_format_changed` and `test_m2_b3_sdm1_table_cell_change_zero_width_allowed_only_for_empty_cell`.
- **Frontend verification:** **`38/38` Vitest (`8/8` files)**, **`tsc -b` (`0` errors)**, **`oxlint src` (`0` warnings/errors)**, **`vite build` (`2.35s`)**.
- **Phase A API compat vs `07d9d2d`:** **`14/14` exact SHA-256 match**.
- **AEDD harness `--repeat 3`:** **`27/27` PASS** (`runs/after-m2-r2-verify.json`).
- **Merge readiness:** Binary `git diff` of R2 `M2` passes `git apply --check` (`exit 0`) cleanly on top of R2 `SEC-F15.2-B`.

---

## 4. Required Output Format & Exact Verdict Lines
Write your focused delta re-review report ONLY to:
`C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\SEC15B-M2-R2-codex.md`

Include:
1. Verification table of the changed R2 SHA-256 hashes (confirming exact match against the tables above).
2. Explicit closure status (`CLOSED` / `OPEN`) for each of **`SEC-B1`**, **`SEC-B2`**, **`M2-B1`**, **`M2-B2`**, **`M2-B3`**, with independent execution evidence.
3. Exact standalone verdict lines:
   - `VERDICT_SEC15B: APPROVED` (or `CHANGES_REQUIRED`)
   - `VERDICT_M2: APPROVED` (or `CHANGES_REQUIRED`)
4. End the file with `AEDD-DONE`.
