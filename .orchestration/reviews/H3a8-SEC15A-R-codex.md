# Independent Gate 6 Review — H3a8 and SEC-F15.2-A

VERDICT_H3A8: APPROVED

VERDICT_SEC15A: APPROVED

- Reviewer: **OpenAI Codex**. Date: 2026-12-01, Asia/Bangkok.
- H3a8: `C:\Users\Admin\contract-diff-aedd`, branch `aedd/integration`.
- SEC-F15.2-A: `C:\Users\Admin\contract-diff-sec15a`, branch `aedd/sec-f15-2a`.
- Both worktrees have base/HEAD `4cb6259f7116b9858e21bc49198f229ffd08da11`.
- These are **separate implementation approvals bound to the exact reviewed hashes**, not a merged-code approval or authorization to skip dependency gates. No commit, merge, staging, push or source/test edit was performed.
- H3a8 is a focused delta re-review of H7-B1, H7-B2, H7-B3 and H7-N1 from `H3a7-R-codex.md`, including affected invariants and new regressions. Previously closed H6 findings and DEC-SAFE are retained; no unrelated milestone is reopened.
- SEC-F15.2-A was reviewed against locked Revision 3 spec `SEC-F15-2A-hotfix-spec.md`, SHA-256 `c55d2bb3ed8b85c9a2ba464f8408d250ccf9994ef04f89d6151a5c58d31c9755`, with Claude note N-A1. Its approved boundary is unchanged: streaming text limits and page cache eviction, not comprehensive PDF resource-bomb containment.
- Official repository write by this auditor: **this file only**. Temporary scripts, results, frontend copy, screenshots and exported HTML/PDF are under `%TEMP%\codex-h3a8-sec15a-independent`. No external agent was called.

Evidence labels: **VERIFIED** means independently executed or checked against the current bytes. **REPORTED** means an author's prior artifact, inspected but not independently reproduced in that exact run. **NOT_VERIFIED** means no such evidence is claimed. Source-derived observations are distinguished from runtime measurements.

## 1. Exact artifact identity

All package prefixes matched before probes. The table includes H3a8's changed artifacts and unchanged dependencies, plus all four SEC files.

### H3a8

| File | SHA-256 |
|---|---|
| `app/engines/change_guard.py` | `dcef3b76972e076feafd843e6cf340ff7e6f87ed9a70237e0731446d7e127124` |
| `frontend/src/App.tsx` | `8d62db99ccb0169770683d329bbbd3168e346e4b793e58bb6035da13740aa8be` |
| `frontend/src/report.ts` | `f5a9e588f5d49751dcdbad9a2dd65649e8287e7c29d7d836ba95410bc55ffeef` |
| `frontend/src/report.test.ts` | `972400e70c36b6e2d86663322f540f63d3fac0ed49f5475f71d66fb0eac251a1` |
| `frontend/src/semanticStage.ts` | `603cc18ee1898f1f8cb88efa9d816dfb5865d1ab6ea342ba0052fc77fabde62a` |
| `frontend/src/semanticStage.test.tsx` | `d497269567839ff1ac6cb534dc43a08735be1009b57201c89e8ef97343b7d5fe` |
| `tests/test_change_guard.py` | `49ee2681f2e651bda894b42a802620ec2fc5cf5f63608e421318a0f90ad452d3` |
| `tests/test_safety_invariants.py` | `6f71e841a8ce57be1119f6e7b94c62ba825ec8267aada8c1666731ed9b01c2d0` |
| `.orchestration/repro/fuzz_change_guard.py` | `94dba333fca7961bdcfe99324b7fb2a21b421cc9ec20f966a4d343be28394925` |
| `app/engines/compact_alignment.py` | `1d24e5f79bb342b283a74dd309747a75babe4e7916428912aa5b28c5c9c12b49` |
| `app/engines/review_priority.py` | `0dbf12bb6019b9a653109369c5f89bc9ce6957b9ffaad76d573d963e8b8baedd` |
| `app/schemas/alignment.py` | `21d7ae598ad8ca39827fd72ec4faf91eac0957a59684def8e582eaf4a65a63b4` |
| `frontend/src/components/AnalysisPanel.tsx` | `90f8bd9c2cbecc00571e0ae83457f61f45ab08665f8588c1f3f91f4539705f1a` |
| `tests/test_review_priority.py` | `42705572c2951d78e59e08dca31a86d1c47f3f9aa61868b6a2623174825b2888` |
| `.orchestration/specs/SEC-F15-2A-hotfix-spec.md` | `c55d2bb3ed8b85c9a2ba464f8408d250ccf9994ef04f89d6151a5c58d31c9755` |

### SEC-F15.2-A

| File | SHA-256 |
|---|---|
| `app/extractors/pdf_extractor.py` | `04d511eac06e9e6690d90733f943ef1e2994ea963ab63aeb86194e0281313cd3` |
| `app/core/jobs.py` | `50226e6f734eca7a8ac8d0615e61a9490b7297c8dabec4fc0c38253a1f30176f` |
| `app/services/document_service.py` | `6c77c1e7f3fcb73f1593c69cc2d83ab106134adc0ecf128b50adf88c61a8eeae` |
| `tests/test_pdf_streaming_limit.py` | `f33c27c783ffb6b798d269961e120284b6d6041fd4894ef7b7ca63251d7a19ec` |

### Whole-worktree fingerprints

SHA-256 of `git diff --binary HEAD --` includes the complete tracked diff. The manifest additionally includes Git-visible untracked files, including the guard/new tests omitted by ordinary `git diff`. Manifest encoding: UTF-8, sorted `relative_path + NUL + sha256(file_bytes) + LF` entries; ignored caches are excluded. This report is excluded from final non-report manifests to avoid a circular identity.

| Task | Fingerprint | SHA-256 |
|---|---|---|
| h3a8 | initial_manifest_sha256 | `501c63dbdf0a4cda5e4ea0b617bf95a894d737789764c272d18ca38c4ac73cf0` |
| h3a8 | final_non_report_manifest_sha256 | `7527da0c640042c0a7b6cdb3c51bed94853ebf080809d10e6fed5d80560208a8` |
| h3a8 | tracked_diff_sha256 | `e8468946169de643da7090c9184c42c9c6e73502ac9be029eea60b73e5327a57` |
| h3a8 | Concurrent addition `.orchestration/reviews/REV4-delta-challenge-claude.md` | `0240eb8ec9a910ece43d9378752a1b02a9a5b9356c6e37eabe39df1669972962` |
| sec15a | initial_manifest_sha256 | `36623e86a3f82fe3458e6f6ef2c01eff10509add0f7da6927f4f3ff4b82787f0` |
| sec15a | final_non_report_manifest_sha256 | `36623e86a3f82fe3458e6f6ef2c01eff10509add0f7da6927f4f3ff4b82787f0` |
| sec15a | tracked_diff_sha256 | `197ec6ee798c82530dd8dfa1edbd115e396d621c065726b2232bec533d387aa4` |

Initial manifests: H3a8 **396 files**, SEC **173 files**. Every baseline file remained byte-identical through final checks. During this review, `.orchestration/reviews/REV4-delta-challenge-claude.md` appeared from concurrent work; this auditor did not create it. Its header explicitly excludes review of H3a8/SEC code, and it did not influence these code verdicts. Its hash is separately recorded below. No implementation, official test, locked spec, index or HEAD changed during the audit.

## 2. Part 1 — H3a8 closure

| Finding | Status | Source evidence and independent result |
|---|---|---|
| H7-B1, HIGH | **CLOSED** | `change_guard.py:134`–157 recognizes every `_NUMBER_WORDS` predecessor before exemption, excludes already exempted compound neighbors, and narrowly retains standalone `một tỷ lệ <non-phí>` / `một tư vấn` controls. `:229`–235 applies that check before permanent exemption. Original quantity-loss pairs, expanded scales and chained compounds all flag in both directions/NFC/NFD/astral variants. |
| H7-B2, HIGH | **CLOSED** | `change_guard.py:58`–131 recognizes bounded numeric accounting interiors; `:167`–170 and `:199`–203 emit separate `ACCOUNTING_PAREN` tokens at the delimiters, value `(-)`. `:362` includes them in numeric signatures; `:428` includes them in reverse-guard candidates. Interior entities cannot mask delimiter tokens. All original forms plus prefix currencies/symbols/fractions pass independent masking probes. |
| H7-B3, HIGH | **CLOSED** | `App.tsx:42`–44 bypasses the toolbar only for a warning-free, review-free empty result. `semanticStage.ts:83`–113 checks result/document/page warnings, document review and incomplete status. Real two-blank-PDF upload now exposes localized warnings, review status and export. `report.ts:35`–47 retains document/page warnings and warning-aware empty messaging. |
| H7-N1, LOW | **CLOSED** | Accounting polarity is now independent of interior entity value/format. `(7 triệu đồng) ↔ (7 triệu VND)` and `(7 triệu đồng) ↔ (7.000.000 đồng)` are quiet end to end, including real HTTP; removing parentheses still flags. |

### Independent numeric/accounting probes

Executed TEMP `h3a8_probes.py`: **38 base pairs × 6 variants = 228 structured comparisons**, plus **264 direct masking checks**. Every structured comparison validates the schema, repeats the result for determinism, compares guard-on/guard-off priority and semantic signals, checks `needs_review == bool(row.warnings)`, and checks reverse warning-code consistency. Result: **0 failed expectations**. This establishes the tested properties, not a general accuracy estimate.

Variants are forward/reverse under NFC, NFD, and astral-prefixed NFD. Fresh stable context:

```text
Điều 1: Điều kiện lưu ký
1. Các bên xác nhận {body} theo quy trình nội bộ.
```

Positive numeric-compound pairs, all `UNEXPLAINED_NUMBER_CHANGE` + review=true:

| Old body | New body |
|---|---|
| `giao năm triệu tập hồ sơ` | `giao năm tập hồ sơ` |
| `giao một triệu tập hồ sơ` | `giao một tập hồ sơ` |
| `giao một trăm tư bản sao` | `giao một trăm bản sao` |
| `giao một nghìn tư bản sao` | `giao một nghìn bản sao` |
| `nộp năm tỷ lệ phí` | `nộp năm lệ phí` |
| `nộp một tỷ lệ phí` | `nộp một lệ phí` |
| `giao một trăm chín chắn cửa` | `giao một trăm chắn cửa` |
| `giao một trăm tư vấn đề` | `giao một trăm vấn đề` |
| `giao hai nghìn lẻ tư bản sao` | `giao hai nghìn lẻ bản sao` |
| `giao một triệu một trăm tư bản sao` | `giao một triệu một trăm bản sao` |
| `giao bảy trăm triệu tập sách` | `giao bảy trăm tập sách` |
| `giao một nghìn linh chín chắn cửa` | `giao một nghìn linh chắn cửa` |

Accounting positive probes compare `số dư ({value}) → số dư {value}` with values:

```text
25 000
25\u00a0000
5 nghìn tỷ đồng
5 triệu đô la
$5,000
USD 5.000
7 triệu đồng
½
−73
EUR\u00a073 000
73,5%
```

`\u00a0` denotes an actual NBSP. Additional positive pair: `số dư (7 triệu đồng) → số dư 7 triệu VND`. All flag. For every accounting value, direct checks cover real opcodes and one full-body coarse replacement, interior `is_value_changed=false` MONEY entities, and duplicated overlapping interior entities, under both directions and all three Unicode variants: **264 passes**. Opening/closing marker characters lie outside the interior spans.

Fourteen quiet controls, all no warnings/review=false in six variants each:

```text
(7 triệu đồng) ↔ (7 triệu VND)
(7 triệu đồng) ↔ (7.000.000 đồng)
( 7 triệu đồng ) ↔ ( 7 triệu VND )
một tỷ lệ nhỏ ↔ một phần nhỏ
triệu tập cuộc họp ↔ tổ chức cuộc họp
kế hoạch đầu tư năm 2026 ↔ kế hoạch kinh doanh năm 2026
cung cấp vật tư phần cứng ↔ cung cấp thiết bị phần cứng
dịch vụ tư vấn pháp lý ↔ dịch vụ quản trị pháp lý
thực hiện chín chắn ↔ thực hiện cẩn trọng
bán lẻ tư bản ↔ bán lẻ bản
thuê một tư vấn độc lập ↔ thuê cố vấn độc lập
áp dụng (xem Điều 5) ↔ áp dụng xem Điều 5
lưu (bản chính) ↔ lưu bản chính
tham chiếu (5 trang) ↔ tham chiếu 5 trang
```

The first three use the `số dư` body prefix in the executable probe. With no explained entity delta, changing `7 triệu` into `7.000.000` can legitimately produce a direct guard warning; the actual pipeline supplies the verified formatting entity and is quiet. This is not suppression of a changed accounting sign.

Additional source/runtime boundary checks:

- `_find_accounting_paren_close` has an 80-code-point candidate span and six-tail-token cap; independent boundary assertions accept an 80-character form/6-token tail and reject 81/7. There is no unbounded lookahead introduced by the redesign.
- `_tokens` does not promote an adjacent ambiguous `một/năm/tư` merely because a numeric token exists across accounting parentheses: tested `một (73)`, `(73) năm`, `năm (7 triệu đồng)`, `(7 triệu đồng) tư`.
- These are bounded heuristic candidates, not a full parser of all possible accounting notation. Ratio-expression parentheses such as `(25/100)`, arbitrarily long tails, line-broken forms, and cases beyond the explicit bounds are not claimed universally covered. No newly reproduced regression in the reviewed acceptance domain was found.
- Priority/signals remain unchanged by disabling the guard across all 228 executions. Real HTTP additionally confirms the repaired numeric/accounting cases and **30 → 90 ngày = HIGH + needs_review=true**, in both directions.

### UI, export and test integrity

VERIFIED through headless Chrome, actual Vite proxy/API/worker, and genuine blank PDF upload built in memory using the existing PDF test helper:

- API: 200, `alignments=[]`, document page warnings `EMPTY_TEXT` and `EMPTY_OR_SCANNED_PAGE`, `needs_review=true`.
- UI: `Có nội dung cần xem lại`, both localized warning labels, `Xuất báo cáo`, and the warning-aware empty-workspace message are visible. The former early-return failure is gone.
- The actual HTML download preserves both old/new page warnings, contains no `không có mục cần xem lại` claim, and prints to PDF with both warning texts retained. Screenshot and rendered PDF were visually inspected.
- Synthetic response-boundary replay separately verifies top-level warning only, document warning only, review flag only, incomplete status, clean empty state and an XSS-shaped warning. Clean empty state retains `Chưa có kết quả`; warning/incomplete cases retain toolbar/review/export. Escaping prevents an `<img>` element; no page JavaScript errors were observed.
- Existing LOW/UNCHANGED/UNASSESSED behavior is covered by the frontend suite. No priority-based suppression was introduced by the delta.

DEC-SAFE remains intact: zero `không` compound exemptions restored; exact six approved quiet-compound cases remain in their conservative positive test with unchanged assertions. AST comparison against the previously documented H3a6 scratch snapshot finds no removed old test functions or changes to old test bodies; only the already authorized six parameter-case moves and additive regressions are present. Tracked test diff still contains only the previously approved date/duration review policy. Frontend delta adds tests; it does not weaken old assertions. The safety suite adds scale-deletion/accounting mutations; no skips/xfails were introduced.

### H3a8 verification commands

Common PowerShell environment:

```powershell
$P = 'C:/Users/Admin/contract-diff/.venv/Scripts/python.exe'
$A = "$env:TEMP/codex-h3a8-sec15a-independent"
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTEST_DEBUG_TEMPROOT = "$env:TEMP/pytest-codex-rev4"
# Both TEMP directories were created before use.
```

| Evidence | Executed command/check | Result |
|---|---|---|
| VERIFIED | `& $P -m pytest -q -p no:cacheprovider tests/test_change_guard.py tests/test_safety_invariants.py tests/test_review_priority.py tests/test_number_safety.py` | Exit 0, **1035 passed**, 35.74s |
| VERIFIED | `& $P -m pytest -q -p no:cacheprovider` in H3a8 worktree | Exit 0, **1487 passed**, 101.84s |
| VERIFIED | `& $P "$A/h3a8_probes.py"` | Exit 0, **228 comparisons + 264 mask checks**, 0 failures; 2.607s internal runtime |
| VERIFIED | Import repro script via `runpy.run_path`, run `_run_metamorphic_oracle(20261201, cases=300)` | **1200 cases**, four properties ×300, 0 violations; 0.438s |
| VERIFIED | `& $P -m experiments.aedd.harness --repeat 3 --output "$A/h3a8-harness.json"` | Exit 0, **27/27 deterministic**, 26 ok + expected over-budget refusal; all app/result hashes equal author's H3a8 artifact; ~8.68s command wall time |
| VERIFIED | In source-identical TEMP frontend: `npm test`, `npm run typecheck`, `npm run lint -- src`, `npm run build` | All exit 0; **31 tests/7 files**, Vitest 10.32s, Vite 2.30s |
| VERIFIED | Uvicorn `app.main:app --host 127.0.0.1 --port 8768`; TEMP Vite `--host 127.0.0.1 --port 5180 --strictPort`; `& $P "$A/h3a8_browser.py"` | Exit 0; **10 real text HTTP comparisons**, real blank-PDF upload, six response-boundary UI controls, actual HTML download/print PDF |
| REPORTED, inspected | `.orchestration/runs/fuzz-h3a8-report.json` | Current guard hash matches; 5000+500 cases, 0 exceptions/nondeterminism/Mode A/symmetric Mode B, **71/3423 raw** asymmetries; 1200 oracle checks, seven-profile benchmark |
| REPORTED, inspected | `.orchestration/runs/eval-h3a8-corpus-report.json` | 68 cases, 14 categories, 0 FN/FP against author's labels |
| VERIFIED, source/artifact | `.orchestration/runs/after-h3a8-verify.json` | Rerun's 27 app/result hashes and determinism agree |

The complete 5000-case fuzz/scaling and 68-case author corpus were **not rerun** in this focused gate. Independent delta probes and the expanded metamorphic oracle were executed; prior H6-8 approval is not reopened. As before, symmetry and a small labeled corpus do not prove semantic completeness or overall accuracy. Existing F-16/A-N7/F-20 limitations and H6-6/H6-7 scope remain inherited limitations, not new H3a8 acceptance requirements.

## 3. Part 2 — SEC-F15.2-A independent verification

### Exception handling, limit wiring and resources

| Acceptance condition | Status | Independent evidence |
|---|---|---|
| Shared exception identity | VERIFIED | `jobs.TextTooLongError is pdf_extractor.TextTooLongError`; jobs imports the extractor class at `jobs.py:10`. No duplicate local class remains. |
| Text-limit error preserved | VERIFIED | `pdf_extractor.py:73` and `:175` re-raise `TextTooLongError` before broad invalid-PDF handlers. All overflow HTTP probes return flat **422 TEXT_TOO_LONG**, never INVALID_OR_ENCRYPTED_PDF. |
| Server/library error discipline | VERIFIED | `page_line_boxes` and `image_coverage` at `:185`–186 execute outside the library handler. Injected RuntimeError from each propagates. OSError/MemoryError and TextTooLongError from extraction remain their own types in both paths. |
| Exact join accounting | VERIFIED | Text path `:61`–69 and layout path `:161`–170 add exactly 2 characters for each later page, including empty pages. Equal limit accepted, +1 refused. |
| No extraction after separator already exceeds cap | VERIFIED | Page 1 length 17 with limit 17 plus empty page 2 raises before page-2 extract; both paths close that page without extracting it. |
| Early stop | VERIFIED | Real 20-page fixtures exceed on page 2; extract visit list is exactly `[1,2]`, never pages 3–20. Closing remaining page handles during `pdf.close()` is not extraction. |
| Per-page close/finally | VERIFIED | `_close_page` at `:27` prefers real `page.close()`; fallback exists only for minimal fakes lacking close. Normal/read-error/limit-error paths close pages; explicit separator-precheck closes before raising. `finally` blocks at `:71` and `:179` cover reads. |
| Cache eviction before next page and before PDF close | VERIFIED | Independent interposition checks every earlier page has cache size 0 and no `_layout`/`_objects` before the next extraction; measurement proxy verifies all caches before real PDF `__exit__`. |
| Live retained memory threshold | VERIFIED | Real unpadded 5/25-page extraction with tracemalloc: table below; both 25-page paths <1 MiB, not merely a spy on close. |
| Extraction route wiring | VERIFIED | `document_service.py:39`–46 passes MAX_TEXT_CHARS to `extract_pdf_file`; jobs `:13`–15 forwards it. |
| Plain PDF comparison wiring | VERIFIED | `jobs.py:25` passes per-job cap to old/new extraction before comparison; existing post-check retained. |
| Structured PDF wiring | VERIFIED | `jobs.py:59` forwards the cap to `extract_pdf_lines`; source-specific length defense and plain-text check remain. |
| All three routes and old/new attribution | VERIFIED | Official route tests + **31 independent TestClient requests through real spawned workers**, exact-limit/+1/join/empty-page/corrupt/encrypted cases; flat `error_code,detail` body and filenames checked. |
| Corrupt/encrypted/page-count/blank-page contracts | VERIFIED | Corrupt/encrypted return 400 correct error; too-many-pages returns 422; empty/scanned warnings retained. Official/full tests plus independent corrupt/encrypted probes. |
| Backward compatibility | VERIFIED | Optional function arguments remain compatible; full backend **1027 tests** and Phase A **14/14** status/body snapshots vs base match. |
| Isolation / clean apply | VERIFIED | Exactly 3 tracked modifications + 1 untracked test, no overlap with H3a8 changed files. A TEMP patch including the new test passes `git apply --check` on H3a8, without applying it. |

Dependency source check: installed `pdfplumber==0.11.10`, `pdfminer.six==20260107`; `Page.close()` calls both `flush_cache()` and `get_textmap.cache_clear()`, matching the locked spec. Direct cache tests also verify a page can be re-read identically after close.

### Independent boundary/resource probes

TEMP `sec15a_probes.py` uses genuine PDF bytes with fresh values:

| Page text lengths | Limit | Expected / observed extracted pages | Outcome |
|---|---:|---|---|
| `[17]` | 17 | `[1]` | accepted |
| `[17]` | 16 | `[1]` | TextTooLongError |
| `[17,0]` | 17 | `[1]` | separator refuses before page 2 extraction |
| `[8,7]` | 17 | `[1,2]` | accepted (8+2+7) |
| `[8,7]` | 16 | `[1,2]` | +1 over cap |
| `[0,0,0]` | 3 | `[1,2]` | refuses third separator before extraction |
| `[8,8,1×18]` | 17 | `[1,2]` | page-2 overflow; no extraction of pages 3–20 |

All seven rows pass separately for `extract_pdf` and `extract_pdf_lines`. Official early-stop fixture also uses a 20-page PDF with a larger second-page overflow; both tests pass.

Real retained memory was sampled **inside a PDF context proxy's `__exit__`, before delegating to the actual PDF close**, after garbage collection. PDF bytes were built before tracing; outputs/page metadata remain live. Values are Python traced live allocations, not process RSS or a bound on arbitrary PDF decoding.

| Extraction path | Pages | Live bytes before PDF close | Every get_textmap currsize | `_layout` / `_objects` cached |
|---|---:|---:|---|---|
| extract_pdf | 5 | 41854 | 0 | 0 / 0 |
| extract_pdf | 25 | 165914 | 0 | 0 / 0 |
| extract_pdf_lines | 5 | 45559 | 0 | 0 / 0 |
| extract_pdf_lines | 25 | 183340 | 0 | 0 / 0 |

The official resource test independently passes with its own unpadded fixture. The 25-page threshold is **<1048576 bytes**; both paths satisfy it comfortably. Outputs/page metadata do grow with document length. This approval does **not** repeat the stronger claim that all PDF memory is constant or only one PDF page object remains alive: N-A1 already documents retained decoded-stream/page references and padded-fixture behavior. Those limitations are part of the locked scope, not a new blocker.

### Independent HTTP contract probes

TEMP `sec15a_http.py` lowers only in-memory service/job cap arguments to **47**, preserving real worker spawning and routes. No production setting/file is edited. Five fresh fixtures:

```text
exact: [47] -> 200
plus_one: [48] -> 422 TEXT_TOO_LONG
join_exact: [22,23] -> 200 (22+2+23=47)
join_plus_one: [23,23] -> 422 (48)
empty_second: [47,0] -> 422 before page 2 extraction
```

Each runs on `/api/v1/documents/extract`; each also runs with the target PDF on old and new sides of `/api/v1/comparisons/pdf` and `/api/v1/comparisons/structured/pdf`: **25 requests**. Six additional requests test corrupted/encrypted PDFs across all three routes. Total **31 passed**, 62.844s script time. Every error has exactly the flat keys `error_code` and `detail`, correct status/code and filename attribution.

### SEC-F15.2-A executed commands

Same `$P`, `$A`, `PYTHONDONTWRITEBYTECODE` and external existing pytest temp root as Part 1, from the isolated SEC worktree:

| Evidence | Executed command/check | Result |
|---|---|---|
| VERIFIED | `& $P -m pytest -v -p no:cacheprovider tests/test_pdf_streaming_limit.py` | Exit 0, **8 passed**, 26.32s; real pre-close cache/memory assertions passed |
| VERIFIED | `& $P -m pytest -q -p no:cacheprovider` | Exit 0, **1027 passed**, 120.63s |
| VERIFIED | `& $P "$A/sec15a_probes.py"` | Exit 0; 14 boundary-path checks, 4 live-memory measurements, both postprocessing error paths preserved |
| VERIFIED | Independent prior-page cache and error-injection one-shot | Both paths evict before next extract; TextTooLongError/OSError/MemoryError preserved |
| VERIFIED | `& $P "$A/sec15a_http.py"` | Exit 0, **31 requests passed**, 62.844s |
| VERIFIED | Phase A snapshot subprocesses from current/base app archives | Exit 0, **14/14** identical status/body SHA-256 pairs vs `4cb6259`; 12.636s |
| VERIFIED | `& $P -m experiments.aedd.harness --repeat 3 --output "$A/sec15a-harness.json"` | Exit 0, **27/27 deterministic**, 26 ok + expected over-budget refusal; ~9.12s command wall time |
| VERIFIED | `git apply --check <TEMP/sec15a-review.patch>` from H3a8 | Exit 0; read-only clean-apply check, no actual apply/merge |
| VERIFIED | `git diff --check` in both worktrees | Exit 0 |

The package names `tests/test_structured_comparison.py`, which does **not** exist at this base. This is a package filename mismatch, not a missing functional verification: the full suite ran the actual `test_structured_jobs.py`, `test_structured_service.py`, API tests, `test_comparison_service.py`, `test_layout_cleaner.py` and `test_process_isolation.py`. No claim is made that the nonexistent path was executed.

Phase A helper normally creates a base directory under the repo. To preserve the write boundary, this audit used `git archive --format=zip 4cb6259 app` into external TEMP and ran the helper's `--snapshot` in fresh subprocesses with per-directory `PYTHONPATH`. No repo-local compatibility temp/cache was created.

Heavy suites ran sequentially; free memory was checked before heavy testing (initial 9.74 GB; later 9.45/8.49 GB). A later observation while H3a8 was already running briefly read 7.98 GB; no second heavy suite was started then. No quota/security controls were bypassed.

## 4. Findings, inherited limits and optional improvement

**H3a8 blocking defects: none found in this focused delta review. SEC-F15.2-A blocking defects: none found.** H7-B1/B2/B3 and H7-N1 are closed as shown above. This is independent code acceptance for these exact artifacts, not a claim that all future safety invariants are proven.

### O-H8-1 — Clarify document-level versus row-level review counts (LOW, OPTIONAL, non-blocking)

- Location: `frontend/src/report.ts:34`, `:56`; UI `App.tsx:63` row-reducer (line number may shift with later edits).
- VERIFIED example: two blank PDFs now correctly expose document/page warnings and review=true, but HTML/PDF header displays `0 thay đổi · 0 cần xem lại`; UI's numeric review stat likewise counts rows only. The warning banners and review headline are visible, so the original H7-B3 hiding defect is fixed.
- This is a **label-clarity opportunity**, not a violated mandatory acceptance condition or a new severity-preservation defect. Optional change: label the number as reviewed/flagged clause rows, or separately state document/page review. Do not inflate row counts with page warnings.
- If implemented, regression: blank-PDF report with zero rows must make clear that zero is the clause-row count while document review remains required. Existing localized warnings/export must remain visible.

Inherited/NOT_VERIFIED here: all arbitrary Vietnamese semantics; accounting syntax beyond the bounded recognizer; adversarial Unicode normalization complexity; global entity-pairing symmetry; future M2–M9 behavior. Closed H6 findings/DEC-SAFE and the prior 176-checksum pilot approval are retained, not re-reviewed as open issues.

SEC-F15.2-B remains responsible for compressed stream inflation, ToUnicode expansion, vector-operator CPU/RAM bombs, OS worker memory limits and deeper PDF DoS hardening. **No PDF bomb containment claim is made for SEC-A**. No unsafe bomb experiment or new production security flow was required or attempted in this scope.

The two tasks have no changed-file overlap, and the read-only apply check succeeds. An eventual integration must still follow the existing dependency/commit/regression gates; this review did not apply the patch or run a combined merged-tree suite.

## 5. Evidence artifacts and integrity

Evidence root: `C:/Users/Admin/AppData/Local/Temp/codex-h3a8-sec15a-independent`.

| TEMP artifact | SHA-256 |
|---|---|
| `final-integrity.json` | `f5869aebeb60fe1099f2357dacd947f3db5729687f015f2f958a44e3c414eb19` |
| `h3a8-baseline.json` | `d53a029e8805c7fc244f9d9fc27b2fda889280e2722145099caf0a661ed25a46` |
| `h3a8-browser.json` | `763c2154ce105e2cfa2aa6fb66e6721807ea60372aac346a527013635f73de80` |
| `h3a8-harness.json` | `7e275846138703c1632a43ba2390e4c415148e6b7e76067ff05c18a39039e5dd` |
| `h3a8-metamorphic.json` | `06511ed37a409cd13ebf7701aeab0b136256e9b2a3b1265feb1f00d8bc4d32cd` |
| `h3a8-probes.json` | `5dea79d5bd1c36a10391be74975191ee67d88b29c42fb11620cd630a0c4ba369` |
| `h3a8_browser.py` | `b00526d7f42fd855998cf921edfa11eda2251cf31753fbe2a611ef9f4368b790` |
| `h3a8_probes.py` | `192d541aba2cfd087993f7cb651a3b1fcbd928e15b3fc988e1ac1c1380bca300` |
| `integrity.json` | `48e5187a4ec9ba74fe4426d86f22913530dc32bf65ffa82bf80dddc3346ae109` |
| `sec15a-baseline.json` | `12b3e68f9f0e8bc06652310eb84df4e32199078f08ae1441df99591db090f47e` |
| `sec15a-compat.json` | `6f30ca0c50371521c63393db4f9d5ed510ffa79218d4234ef9723b7e38885b10` |
| `sec15a-harness.json` | `bef7e6ad8702de197ffd1d252679e781ad99b1dc0a5e23f6e4e4da7a832f57ac` |
| `sec15a-http.json` | `339673a028927c3f63d79001b2731018ec2834c1c7a4c562c65d319773641aeb` |
| `sec15a-probes.json` | `8c85f62634a6cfe9ad811178c5c27901fd2cae9d55fa8320758e96435e0594f6` |
| `sec15a-review.patch` | `b5d036f327840176c8632a2ee2df80ee51bb9e4f2858a6299ccb0bc523a37a7c` |
| `sec15a_http.py` | `7ccc145f3a5160bdcce94aa8bb09726ba44c5fc419cfb6d6cad0c6aa52be7218` |
| `sec15a_probes.py` | `b11f1ff0e668024557a4baa238fc1585e614f0fa6cc073d2dc9ce4d6185dce88` |

Temporary evidence may later be cleaned by the OS; minimal inputs/results are preserved above. Independent probe scripts assert the observed acceptance properties and were not added to official tests. Frontend tests/build ran only on a source-identical TEMP copy using existing installed dependencies; no install/upgrade was performed.

VERIFIED final pre-delivery state: all **396 H3a8 baseline files** and **173 SEC baseline files** are unchanged; HEAD in each remains `4cb6259f7116b9858e21bc49198f229ffd08da11`, with no staged changes and unchanged complete tracked-diff fingerprints. SEC status still lists exactly its four allowed files. H3a8 has this auditor’s report plus the separately fingerprinted concurrent REV4 review; no other baseline content changed. Source/config files in the frontend TEMP copy are byte-identical to reviewed H3a8. Main/demo repository tracked worktree and index remain clean; `git -C C:/Users/Admin/contract-diff diff 6dd3d8c -- output` is empty. The prior 176/176 checksum conclusion was preserved; its full re-audit was intentionally not reopened.

The report itself was reopened and checked for both separate verdicts, all hash/closure/verification sections, no unresolved placeholders, and the exact completion sentinel. No production source, official test, frozen output, Git index or Git history was changed by this audit.

AEDD-DONE
