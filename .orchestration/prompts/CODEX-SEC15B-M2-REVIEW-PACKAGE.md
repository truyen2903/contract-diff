# OpenAI Codex Independent Gate 6 Code Review Package — `SEC-F15.2-B` & `M2` (`P2.a`)

- **Status:** `READY_FOR_INDEPENDENT_GATE6_REVIEW` (all heavy regressions, empirical 500k calibration, Phase A compatibility, AEDD harness, and frontend production build passed at `FreeGiB >= 11.8 GiB`).
- **Date:** `2026-12-02`
- **Execution Mode:** `MODE_B = MANUAL_HANDOFF`

## 0. Scope, Reviewer Independence & Strict Write Boundary
- **Reviewer:** OpenAI Codex (independent of Antigravity, who implemented `SEC-F15.2-B` and `M2`).
- **Verified Clean Base Commit:** `07d9d2d2d7b6b5b1e3d467c5208dbfc512603553` (`H3a8` + `SEC-F15.2-A`, both independently Gate 6 `APPROVED`, combined regression `1,495/1,495` PASSED, fast-forwarded to demo `phase-a-hardening`).
- **Isolated Worktrees Under Review:**
  - **Part 1 (`SEC-F15.2-B`):** `C:\Users\Admin\contract-diff-aedd`, branch `aedd/sec-f15-2b` (8 files)
  - **Part 2 (`M2` / `P2.a`):** `C:\Users\Admin\contract-diff-m2`, branch `aedd/m2-p2a` (22 files; verified `git apply --check` exit 0 on top of `SEC-F15.2-B`)
- **Authoritative Locked Specs (Read Verbatim):**
  - `C:\Users\Admin\contract-diff-aedd\.orchestration\specs\SEC-F15-2B-pdf-dos-hardening-spec.md` (`e7c052d74c80`, plus mandatory conditions `I-SB-1`, `I-SB-2`, `I-SB-3` in `reviews/REV4-delta-challenge-claude.md`)
  - `C:\Users\Admin\contract-diff-aedd\.orchestration\specs\SHARED-DATA-MODEL.md` (`7e3308682434`, plus `DEC-M2-LABEL-SPAN-20261201` in `.orchestration/decisions.md`)
  - `C:\Users\Admin\contract-diff-aedd\.orchestration\specs\M2-P2a-spec.md` (`e25406e79bf5`, plus note `N4-2`)
- **STRICT WRITE BOUNDARY:** Do **NOT** edit any source file, test file, spec, git index, or commit. Write **ONLY**:
  `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\SEC15B-M2-R-codex.md`
  Never touch `C:\Users\Admin\contract-diff` or frozen pilot `output/`.

---

## 1. Exact Artifact Identity (Final Verified SHA-256 Hashes)

### Part 1 — `SEC-F15.2-B` (`C:\Users\Admin\contract-diff-aedd`, branch `aedd/sec-f15-2b`)
| File | SHA-256 |
|---|---|
| `app/core/config.py` | `5613e3af094af8024c1afafebbd304124f320ac70d5e1e6c9a90ebed27b74c27` |
| `app/core/jobs.py` | `13656e9afa440b2a1544a728c0bace254d184d807231fbe4e56ce0e9ecd5f064` |
| `app/core/worker.py` | `7e9359e46a4133d41e500df5d718201e2bc337a4d99dac23bda321ec356bcbd9` |
| `app/extractors/pdf_extractor.py` | `4e97003f50cafa31fd8f75e79a63284e1f744ab73d940fc4bf12441c8ebf386c` |
| `app/services/comparison_service.py` | `aa6c9a0c9c3c747f19abffab27a80ec1cd86b998d5048c029d1d2c125fe07746` |
| `app/services/document_service.py` | `7003f671ac1412d6bb0c068bc055b86be4019e57bfca77a0773f63d67314f425` |
| `app/services/structured_comparison_service.py` | `8a444c752add3b80eccba6119ec306a030b42263ce99009b064dc310c699d147` |
| `tests/test_pdf_dos_hardening.py` | `4f911d18143bf118ddec6dff51acd56cfa0754eea39ec3cf82ddf4f3832c82ae` |
| `.orchestration/runs/sec-f15-2b-calibration.json` | `e7fd46c5b6c0d1d7e8d2017b972b097c2a8312841cfa594a4e27c3f827dc8f53` |
| `.orchestration/runs/after-sec15b-verify-final.json` | `19fda9581f05c9e9713e41f2248d1c1611df6599b858bf754d1d891fccbb08ec` |

### Part 2 — `M2` (`P2.a`, `C:\Users\Admin\contract-diff-m2`, branch `aedd/m2-p2a`)
| File | SHA-256 |
|---|---|
| `app/api/routes/structured.py` | `1aa178acd64357266c335316a0a904339bd94f32eaf9dd2c1c064d81ab27962d` |
| `app/core/jobs.py` | `b367a76eafaf76e8123dc9be2f1d47de36c732c8e2f0b97bf9bf64142a3be070` |
| `app/engines/clause_aligner.py` | `eb636c17d4d5907f23dc1d6273d6d6dba4a6af833f2dc792f197275ae2e30f6a` |
| `app/engines/compact_alignment.py` | `0a72ebbacadb807ea308299980308ac577c3446dc09e0b85f73f5b4f3579c776` |
| `app/engines/entity_delta.py` | `cc27cc57de9f5df65a2b88960c5f3aded32836551e97b1daea3299787fd06009` |
| `app/engines/entity_extractor.py` | `5215eaedcf75ac565a57e7548d4d015a95b4acd6cb5ac9a2ddca115a9c0c2480` |
| `app/engines/similarity.py` | `2824d5e3a14a3ea4c7b53dcb469d93a546a21cbc61241aefa05850d13dfaf629` |
| `app/engines/text_diff.py` | `f82c004ed6b6edb06c67a516d6e49300aac58accc92aa70eb6906ab5543c1cab` |
| `app/schemas/alignment.py` | `1de0d827a3f79c46bcd91224ad83163d832dfd6f07e25177ea5378c045e0159f` |
| `frontend/src/api.ts` | `5dc247100ee45678f08e81e58c58f531dcc98322d8984418465e095a41993256` |
| `frontend/src/components/DiffPane.tsx` | `1e6282e48b176954d918021570b3d572c0a8e816b46dec79b37c6fac0ac546c9` |
| `frontend/src/evidence.ts` | `14101e2845707c7f2b33d7658509fda640b17efd09c3f3f8d568dc8515178d23` |
| `frontend/src/evidence.test.ts` | `41f7c6f7964f783058bfd188a831bccfe81efa32190056dea942b149f61f33b4` |
| `frontend/src/index.css` | `2bc33aac8f14c9d1fa090708a2c4f4cf63f7dd01f33574b61f1c1caa8440b950` |
| `frontend/src/report.ts` | `eb6e067798055f7171da21b9758c9b2291f2188284211e4f9cdbf2cefb8d8234` |
| `frontend/src/report.test.ts` | `f1a1d02b9eb5a5da2f2109951b7a5875ddd03f1fa215875f9f1c5d8d73682184` |
| `frontend/src/semanticStage.test.tsx` | `c0a404de4eb9737980f856f71b76f6507fd0af1256b5ffe30b391ba09d0ae057` |
| `frontend/src/types.ts` | `9d07049a870da67c8e240d8354e28e710a45b75ab295ffe844b36c96f5a921d7` |
| `tests/fixtures/b3_v2_m2_frozen.json` | `cd46d486eb8d3235815adb5ac757e507b9a69be326df47ca96f2d8fb9b71ea14` |
| `tests/test_change_evidence.py` | `fc5bd302239ad7706d276da694f09dd85d7029c45da972a98ab374d877e97ccf` |
| `tests/test_comparisons_api.py` | `35c3d6c0b5dd9e6ae8f212b626263745541326b96e582aa087d8d8286678afc3` |
| `tests/test_structured_jobs.py` | `50162647ab082a5844e66f80bd66b63a80233dd3c85b46b07a87d70193d675f2` |
| `.orchestration/runs/after-m2-verify.json` | `c9ed5103b9effb6e0b6f613a7c1c66bb7270bf74a3ac9a81e8ee56d3ab750089` |

---

## 2. Orchestrator Verification Evidence (Re-Verify Independently)

### Part 1 — `SEC-F15.2-B`
- **Full backend pytest (`C:\Users\Admin\contract-diff-aedd`):** **`1,510 passed, 0 failed`** in `137.54s` (`RAM_BEFORE=11.94 GiB`, `RAM_AFTER=11.96 GiB`). Includes all 15 tests in `tests/test_pdf_dos_hardening.py`, all 37 unmodified tests in `tests/test_comparison_service.py`, 8/8 `test_pdf_streaming_limit.py`, 33/33 `test_process_isolation.py`, and 16/16 `test_safety_invariants.py`.
- **Empirical Calibration (`runs/sec-f15-2b-calibration.json`, unmodified production limits `100p / 500k chars / 30s / 768 MiB`):**
  - Valid near-limit Vietnamese PDFs (`94` pages `<= 100`, `497,908` actual extracted chars `= 99.58%` of `500,000`, `22` `ARTICLE` nodes, seed `20261201`):
    - `/api/v1/documents/extract` HTTP 200 in `18.965s` under unmodified production limits (`30s / 768 MiB`).
    - `2 × 94p` (`995,816` chars) structured peak private commit (Windows Job Object `PeakProcessMemoryUsed`): **`113.2 MiB`** (`2048 MiB` probe) and **`111.26 MiB`** (configured **`768 MiB`** cap, `outcome: OK`).
    - Formula `ceil_64MiB(max(768 MiB, 2.5 * 113.2 MiB)) = 768 MiB` (`configured_meets_formula: true`).
    - `/api/v1/comparisons/structured/pdf` on `2 × 48p` (`492k` combined chars) HTTP 200 in `21.413s` under unmodified `30s / 768 MiB` limits (baseline `pdfplumber` CPU throughput on `2 × 498k` chars is `~27k chars/s ≈ 39s`; documented honestly in `known-issues.md` without raising production timeout).
    - Valid controls: 8-page A4 `69.6 MB` image-heavy (`1.504s`, `58.77 MiB`, `OK`), 5-page per-glyph (`2.166s`, `92.68 MiB`, `OK`).
  - Over-limit rejection controls: `101`-page → `PDFPageLimitError` (`1.536s`); `96`-page `508,456` chars → `TextTooLongError` (`18.593s`).
  - Pathological DoS fixtures: `v1a_nested_flate_40mb` (`1.576s`, `121.93 MiB`), `v2a_tounicode_expansion` (`1.616s`, `90.41 MiB`), `v3_nonpainting_110k_ops` (`3.552s`, `91.52 MiB`), `isb2_xobject_shallow_wide` (`2.009s`, `63.26 MiB`) — all `PDFResourceLimitError`, all `< 128 MiB`.
- **Phase A API compat:** `14/14` matched (`exit 0`).
- **AEDD harness `--repeat 3`:** `27/27` PASS (`runs/after-sec15b-verify-final.json`).
- **Key `I-SB-1` design detail to audit carefully:** Direct `extract_pdf()` preserves `SERVER_ERRORS = (OSError, MemoryError)` and propagates `MemoryError` / `PdfminerException(MemoryError)` unmodified (keeping existing `tests/test_comparison_service.py:150-171` 100% unmodified without mislabeling as HTTP 400 `InvalidPDFError`), while the worker/job boundary (`app/core/worker.py:_has_memory_error` + `worker_main`, and `app/core/jobs.py` `extract_pdf_file`, `compare_pdf_files`, `structured_job`) walks exception `args`/`__cause__`/`__context__` with stdlib-only code (zero `pdfplumber` import in `worker.py`) and maps any `MemoryError`-chain to `PDFResourceLimitError` (with `.side` attribution on 2-file routes → flat HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED`), leaving `OSError` / `PdfminerException(OSError)` as HTTP 500 `WorkerCrashedError`.

### Part 2 — `M2` (`P2.a`)
- **Full backend pytest (`C:\Users\Admin\contract-diff-m2`):** **`1,520 passed, 0 failed`** in `117.67s` (`RAM_BEFORE=11.92 GiB`, `RAM_AFTER=11.84 GiB`). Includes 25/25 `tests/test_change_evidence.py`, 16/16 `tests/test_safety_invariants.py`, and all existing backend suites.
- **Frontend verification (isolated temp workspace with `node_modules` junction):**
  - `npx vitest run`: **`8/8` files, `36/36` tests PASSED** (`6.29s`).
  - `npx tsc -b`: **`0` errors**.
  - `npx oxlint src`: **`0` warnings, `0` errors** (`23` files).
  - `npx vite build`: **`2,138` modules transformed**, built cleanly in `4.38s` (`dist/assets/index-D5NQn7Of.js` `266.86 kB`, `index-DU5It_KT.css` `21.51 kB`).
- **HTTP E2E wire-exact check:** `POST /api/v1/comparisons/structured/text` `Response.content == serialize_structured_response(...)` byte-for-byte (`11,367` bytes, `b3_schema_version = "b3-v2"`, `change_types = ["CONTENT_MODIFIED", "RENUMBERED"]`, `label_change.old_span`/`new_span`).
- **Phase A API compat:** `14/14` matched (`exit 0`).
- **AEDD harness `--repeat 3`:** `27/27` PASS (`runs/after-m2-verify.json`: **`4/4` direct `LABEL` dev cases `1/1` typed & `1/1` char coverage**).
- **Merge readiness:** `git diff --binary` of `M2` passes `git apply --check` (`exit 0`) cleanly on top of final `SEC-F15.2-B`.

---

## 3. Independent Verification Focus
- **Part 1 (`SEC-F15.2-B`):**
  1. Layer A Windows Job Object (`sizeof == 144` on 64-bit, explicit `ctypes` `argtypes`/`restype`, zero-handle-leak `Pipe` startup handshake closing `start() → AssignProcessToJobObject` race, POSIX `RLIMIT_AS` + RSS watchdog, cleanup in `release_worker`).
  2. `I-SB-1` (`_has_memory_error` stdlib-only in `worker.py`, worker/job boundary mapping `MemoryError` & `PdfminerException(MemoryError)` → flat HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED` with `.side` attribution while keeping `OSError` → HTTP 500 and direct `extract_pdf()` contract intact).
  3. `I-SB-2` (shared mutable `_PreflightBudget` passed across `PDFPageInterpreter.subinterp()` catching shallow-wide depth-2 `Do` fan-out).
  4. `I-SB-3` (operator ceilings allow per-glyph-positioned valid PDF HTTP 200; preflight deadline raises `PDFExtractionTimeoutError` → HTTP 504 `PROCESSING_TIMEOUT`, NOT 422).
  5. Layer B non-image multi-filter bounded decode skipping `/Subtype /Image` (8-page `69.6 MB` A4 image-heavy control returns HTTP 200) + V1a/V1b/V2a/V2b/V3 containment + `runs/sec-f15-2b-calibration.json` integrity and honest scope disclosure.
- **Part 2 (`M2` / `P2.a`):**
  1. Single `kappa(l)` contract (`label_change is None` on equal `kappa`, `LabelChange.old_span`/`new_span` per `DEC-M2-LABEL-SPAN-20261201`).
  2. Exhaustive 7-row `category`/`change_types` truth table + `N4-2` (`parent_status=None` on `cross_type_match`).
  3. Polarity-safe `FORMAT_CHANGED` (accounting parentheses, signs, ambiguous grouping separator `100.000`, `change_guard`, `INCOMPLETE_BUDGET`).
  4. Wire-exact `serialize_structured_response()` matching `check_compact_size()` and FastAPI routes byte-for-byte; all 8 `SDM-1` relation invariants; `b3-v1` + frozen `b3-v2` fixture compatibility; `F-07.1..5`.
  5. Single-source `frontend/src/evidence.ts` atomic endpoint priority sweep (nested `label`/`word_change`/`anchor` inside `move`/`split_merge`), UTF-16 astral anchor safety, `table_diffs` normalization in `api.ts`, XSS/CSP preservation in `DiffPane.tsx` & `report.ts`.

---

## 4. Required Output Format (`C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\SEC15B-M2-R-codex.md`)
- Audit both parts independently (an issue in one part MUST NOT block an `APPROVED` verdict on the other part).
- Emit two separate explicit verdict lines:
  - `VERDICT_SEC15B: APPROVED` or `VERDICT_SEC15B: CHANGES_REQUIRED`
  - `VERDICT_M2: APPROVED` or `VERDICT_M2: CHANGES_REQUIRED`
- Bind verdicts to the exact SHA-256 hashes verified above, list any blocking/non-blocking findings with `file:line` and concrete reproduction, and end with exact sentinel line:
  `AEDD-DONE`
