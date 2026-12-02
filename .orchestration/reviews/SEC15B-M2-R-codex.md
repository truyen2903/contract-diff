# Independent Gate 6 Review — SEC-F15.2-B and M2 (P2.a)

VERDICT_SEC15B: CHANGES_REQUIRED
VERDICT_M2: CHANGES_REQUIRED

Review date: 2026-12-02. Reviewer: OpenAI Codex, independently examining Antigravity's implementations. Neither verdict depends on the other verdict. No approval, integration, or release authorization is implied by successful tests or matching hashes.

SEC15B has an unconditionally claimed OS containment layer that fails open when its setup fails, and its locked near-limit production acceptance criterion is not met. M2's normal producer passes the focused money/polarity tests, but its frozen schema accepts forbidden format-only claims; a real format-only label edit disappears from the exported report; and relation validation permits empty evidence for a non-empty table cell.

## 1. Scope, authority, identity, and method

Reviewed worktrees, both at base HEAD `07d9d2d2d7b6b5b1e3d467c5208dbfc512603553`:

- SEC15B: `C:\Users\Admin\contract-diff-aedd`, branch `aedd/sec-f15-2b`: seven tracked modified files and the new `tests/test_pdf_dos_hardening.py`.
- M2: `C:\Users\Admin\contract-diff-m2`, branch `aedd/m2-p2a`: eighteen tracked modified files and four new files, including the frozen M2 fixture.

Read the three authoritative locked specifications in full, the I-SB-1/2/3 conditions and N4-2 in `REV4-delta-challenge-claude.md`, and `DEC-M2-LABEL-SPAN-20261201`. The decision governs `LabelChange.old_span/new_span`; the older spec's `old_number_span/new_number_span` names were not incorrectly required. Existing design approvals were not re-opened.

Inspected the new tests before implementation; followed affected callers through worker/jobs, extraction, services, routes, schema/serializer, alignment/entity processing, frontend normalization, shared projection, live React rendering, and HTML export. Inspected the installed pdfminer interpreter implementation to verify `subinterp()`/`dup()` behavior and the copied dispatch loop. Reviewed the existing assertions as evidence, rather than treating the reported full-suite totals as proof of all acceptance criteria.

Evidence terminology:

- **EXECUTED:** performed during this review on the identified source bytes.
- **ARTIFACT:** read from the hash-bound supplied evidence; not represented as independently re-running that command.
- **DERIVED:** follows from inspected code/specification; runtime limits are stated separately.

No external agent, external CLI agent, web service, commit, merge, or push was invoked. Dependency binaries were reused read-only from the existing `contract-diff\.venv`; no dependency was installed. No source, official test, fixture, locked specification, frozen pilot output, or git staging content was edited. `git diff --check` on SEC15B reported no whitespace errors; no staged diff was present.

### Write-boundary deviation and correction

The package allows only this report to be written. Most execution used `python -B`, inherited `PYTHONDONTWRITEBYTECODE=1`, disabled pytest cache/plugin autoload, in-memory inputs, and stdin/stdout transport. However, an over-broad SEC15B test selection inadvertently included THREE disk-IPC worker tests. Their production `run_in_worker()` calls created temporary directories/job pickle files (and one temporary PDF), then failed because Windows spawn cannot load a `<stdin>` main module. Production cleanup removed those temporary directories. This was a transient write-boundary violation by this review, not authorization to write scratch artifacts, and is disclosed explicitly. No protected implementation artifact changed. No child of that test runner remained in the later OS process check; the later temporary-directory listing contained only pre-existing directories dated November 29–December 1, not new December 2 `contractdiff-*` leftovers. Those pre-existing directories were not changed or deleted.

The three cases were re-run successfully using an in-memory job adapter, without editing their source. This adapter does not verify multiprocessing IPC. Subsequent adversarial subprocesses used `python -B -c`, pipes, and an explicitly verified Job Object attachment, with no on-disk job or PDF files. No full native disk-IPC suite/build was attempted afterward. This review therefore does not claim perfect compliance with the package's write-only boundary, nor a clean full-suite re-run.

## 2. Blocking findings

### SEC-B1 — HIGH: the unconditional OS memory boundary fails open

**Location:** SEC worktree `app/core/worker.py:148`, `:165`, `:171`, `:392`, `:411`, `:414`; POSIX counterpart `:236`–`:245`.

**Contract:** SEC spec §2.1, Layer A and N-B3 require an active OS cap before job/PDF access. A ready handshake is only a security boundary if failed cap setup prevents the ready signal.

`_create_windows_job()` returns `None` on `CreateJobObjectW` or `SetInformationJobObject` failure. `_assign_windows_job()` returns `False` on `OpenProcess`/assignment failure. `run_in_worker()` checks neither outcome: a missing job handle skips assignment, a false assignment result is ignored, and `ready_write.send_bytes(b"1")` still follows. On Windows there is no RSS-watchdog fallback. A deadline still limits time, but the unconditional memory guarantee is absent precisely on setup failure. Host/process job restrictions or OS failures must not silently convert this into an uncapped PDF parser.

**EXECUTED, deterministic fault injection:** ran the actual parent control flow with fake process/pipe handles and in-memory `open()`/temporary-directory doubles, then separately forced (a) `_create_windows_job -> None`, and (b) a non-null handle with `_assign_windows_job -> False`. Both returned the synthetic successful worker result after sending READY:

```text
CreateJobObjectW fails: result=uncontained-result; READY_SENT; successful result accepted
AssignProcessToJobObject fails: result=uncontained-result; READY_SENT; successful result accepted
```

This proves that the parent authorizes execution without verified attachment. It does not claim that the fake-process probe actually parsed an uncontained PDF. Separate real Windows probes established that attachment normally succeeds and enforces the cap.

**Additional EXECUTED fault injection:** supplied a stdlib `resource` stub whose `setrlimit()` raised `OSError`. `worker_main(..., as_limit_bytes=123456)` swallowed it, executed the job, and sent `('ok', 7)`. This is a simulated POSIX setup failure, not native POSIX verification. The Linux RSS poll is asynchronous and does not replace the promised hard address-space bound.

**Required correction:** fail closed on required containment setup failure. Do not send READY until successful Windows creation/configuration/attachment has been verified; terminate and reap on failure through the existing cleanup path. Do not continue the PDF job after required POSIX AS-limit installation fails. Add failure-path tests proving no job/PDF access and no slot/handle leak. A normal 500 failure for inability to establish containment is preferable to processing uncapped input; this is distinct from classifying a genuine input resource exhaustion as 422.

### SEC-B2 — HIGH: locked production near-limit and acceptance evidence are not satisfied

**Location:** SEC spec §3.2–§3.6; `.orchestration/repro/calibrate_sec15b_memory.py:353`, `:462`–`:497`; `tests/test_pdf_dos_hardening.py:487`–`:503` and operator/image timing assertions.

**ARTIFACT:** the two valid 94-page PDFs each contain 497,908 extracted characters. Their structured runs took 39.816s at the 2,048 MiB measurement cap and 39.208s at 768 MiB. BOTH runs use the custom calibration job with a 180-second preflight deadline and a 180-second parent timeout override. Only the smaller 2 × 48-page/approximately 492k combined-character case is HTTP 200 inside 30 seconds. Honest disclosure of the larger case's throughput is good evidence, but no supplied decision waives the locked requirement that a valid near-500k-per-document structured comparison succeed under production limits.

**EXECUTED counterexample:** regenerated the exact 94-page old/new fixture bytes, verified both SHA-256 values (listed below), passed them through memory-backed file handles to the unmodified production `compare_structured_pdf_files()` job in a real subprocess, attached an actual 768 MiB Windows Job Object before releasing it, and enforced a 30-second parent deadline. The job did not finish; the parent killed it at 30.018s, with peak private commit 86.03 MiB. This probe substituted only file transport and did not run the actual HTTP/multiprocessing path, so no independent HTTP 504 response is claimed. It does independently corroborate the production deadline failure using the exact fixture bytes and production job limits.

Other acceptance-evidence gaps remain:

- The locked operator-bomb bound is `< 2.0s`. The supplied calibration records 3.552s for the non-painting fixture, while official tests accept `< 5.0s`. Independent bounded probes also observed 2.372s for non-painting, 3.779s for unpainted rectangles, and 2.389s for painted rectangles (including about 0.35–0.4s child import overhead). These are measurements, not hardware-independent timing guarantees.
- The official image-heavy control permits `< 10.0s`, rather than the locked `< 2.0s`. The independent direct extraction control did meet 2 seconds; the point is that a green assertion does not enforce the locked limit.
- V2b acceptance requires actual cap containment with the specified 422 outcome. The official test explicitly accepts an ordinary successful extraction. Its builder repeats the same `<0000>..<FFFF>` ranges thirty times. The independent capped run completed successfully in 7.239s at 59.79 MiB, so this fixture does not demonstrate the claimed high-memory bfrange rejection. This observation does not establish a memory-cap escape: the real early-allocation and xref probes did establish cap enforcement.

The memory calibration FORMULA itself is consistent: `ceil_64MiB(max(768 MiB, 2.5 * 113.2 MiB)) = 768 MiB`. Its four recorded source bindings match. That memory result must not be promoted into an unmodified-production-timeout pass.

**Required correction:** satisfy the locked valid-workload requirement with actual production-path evidence and tests enforcing the specified outcomes, or obtain an explicit authorized acceptance/specification change through the project's governance. This review does not authorize raising production limits or editing locked artifacts. Supply a V2b fixture that actually exercises the intended residual failure instead of allowing OK as proof of rejection. Keep memory measurement and end-to-end production success separately labelled.

### M2-B1 — HIGH: the validator/serializer accepts forbidden FORMAT_CHANGED claims

**Location:** M2 `app/schemas/alignment.py:609`–`:614`, `:634`–`:639`, `:996`–`:1004`.

**Contract:** SHARED §1.3 requires `CONTENT_MODIFIED` for a non-format body edit or a fired `change_guard`; M2 §2.1 additionally requires complete semantics, non-empty entirely unchanged entity deltas, zero guard warnings, and no non-format residue. The frozen `b3-v2` validator is explicitly required to enforce this state machine.

The validator checks that exactly one body marker is present and that incomplete semantics forbid FORMAT_CHANGED. It does not reject FORMAT_CHANGED when entity values changed, guard warnings are present, deltas are absent, or non-format residue remains. The producer currently handles the tested natural inputs correctly; this finding concerns a demonstrated hole in the required schema boundary, not a claim that the current producer naturally emitted the forged cases.

**EXECUTED reproduction, M2 worktree (no disk writes):**

```python
from app.core.jobs import compare_structured_texts
from app.schemas.alignment import serialize_structured_response

for before, after in [("10 triệu đồng", "20 triệu đồng"),
                      ("(5 triệu đồng)", "5 triệu VND")]:
    result = compare_structured_texts(
        f"Điều 1: Phí\n1. Số dư tài khoản kỳ này là {before} theo biên bản.",
        f"Điều 1: Phí\n1. Số dư tài khoản kỳ này là {after} theo biên bản.")
    row = next(r for r in result["alignments"] if r["node_type"] == "CLAUSE")
    row["change_types"] = ["FORMAT_CHANGED"]
    serialize_structured_response(result)  # incorrectly succeeds
```

Before tampering, both were correctly CONTENT_MODIFIED. The first retained `CRITICAL_PRIORITY_CHANGE`; the second retained `UNEXPLAINED_NUMBER_CHANGE`. Nevertheless, validation and serialization accepted the forged format marker and emitted 6,649/6,701 bytes respectively. The frontend treats that marker as format-only body evidence, so the schema can certify a contradictory presentation even though review warnings remain visible.

**Required correction:** enforce the four format-only preconditions at the `b3-v2` validation boundary, including warning/delta/value/residue consistency, using the same canonical rule rather than divergent predicates. Preserve `b3-v1` behavior. Add negative tests for changed money, accounting parentheses/signs, guard warnings, empty deltas, and non-format residue for both MODIFIED and MOVED_AND_MODIFIED. Do not change the currently correct producer classification to make a negative test pass.

### M2-B2 — MEDIUM: real label-format edits are hidden and exported as no change

**Location:** M2 `frontend/src/report.ts:33`–`:34`; `frontend/src/evidence.ts:80`–`:86`; affected unchanged caller `frontend/src/App.tsx:63`.

**EXECUTED, real backend result:**

```text
old: Điều 2: Thanh toán\n1. Bên B bàn giao tài liệu.
new: ĐIỀU 2: Thanh toán\n1. Bên B bàn giao tài liệu.
ARTICLE: category=UNCHANGED; change_types=[FORMAT_CHANGED];
         needs_review=False; label_change=None
```

Those backend fields are CORRECT under the locked kappa contract. However, `buildEvidenceSegments()` only obtains label evidence from `label_change`, returning an entirely `equal` segment for this node. `buildHtmlReport()` filters out the row because its category is UNCHANGED and it needs no review. Running the actual TypeScript report implementation on the actual backend payload produced ZERO `<article>` elements and the sentence `Hai phiên bản không có thay đổi và không có mục cần xem lại.` The summary also counts zero changes by category alone.

This is not an inference from a hand-written fixture: the payload came from the reviewed M2 backend, and the actual report implementation was loaded in Node after type erasure and in-memory import resolution. No browser layout claim is made.

**Required correction:** include non-empty structural/format `change_types` when determining visible changed rows and counts, and project the label-format evidence without inventing a non-null `label_change` for equal kappa. Preserve the schema truth table. Add a backend-result-to-report regression covering this exact format-only label edit; ensure the live UI can show the evidence as well.

### M2-B3 — MEDIUM: SDM-1 allows zero-length evidence for a non-empty table cell

**Location:** M2 `app/schemas/alignment.py:847`–`:850`.

**Contract:** SHARED §1.2 invariant 4 and N-SDM-1 allow zero-width table spans for EMPTY cells only. Non-empty cell/content evidence must have `start < end`.

The implementation treats EVERY `TABLE_CELL_CHANGE` like `CONTENT_ANCHOR`, accepting `start == end` without checking the referenced cell or its contents.

**EXECUTED reproduction:** start from the unmodified test helper `_make_split_base_payload()` (which validates before mutation). On its old clause node, provide a valid model-level table grid with first cell span `[3,6)` containing the non-empty text `Câu`; set an existing member evidence to:

```json
{"side":"old","node_id":"<existing old member>",
 "kind":"TABLE_CELL_CHANGE","span":{"start":3,"end":3},
 "cell_ref":{"table_index":0,"row_index":0,"col_index":0},
 "paired_with_index":1}
```

The grid comprised two rows `[3,10)` and `[11,18)`, with two cells each (`[3,6)`, `[7,10)`; `[11,14)`, `[15,18)`), so all existing span containment checks passed. `StructuredComparisonResponse.model_validate()` accepted the zero-width claim for the known non-empty first cell. The simpler version without a cell reference/grid is also accepted.

**Required correction:** permit the empty-cell exception only when the referenced, validated cell is actually empty; otherwise require a non-empty evidence span. Check the cell reference against its owning node's grid. Add both positive empty-cell and negative non-empty-cell tests. This is a failure of M2's required shared relation base even though today's M2 producer returns `relations=[]`; it is not a demand to implement future table matching in M2.

## 3. Independent execution evidence

### Environment and resource handling

Windows x64; Python `3.14.3`, pdfplumber `0.11.10`, pdfminer.six `20260107`, pytest `9.1.1`, FastAPI `0.143.3`, Pydantic `2.14.1`, httpx `0.28.1`; Node `v24.15.0`. Before substantial execution, Win32 `GlobalMemoryStatusEx` reported 11.159 GiB free / 31.309 GiB total, above the package's 8 GiB gate. No unrelated application was closed or process killed. Only review-created subprocesses were terminated at their own deadlines.

### Backend tests and harness

| Worktree / execution | Result | Limits of this result |
|---|---|---|
| M2: change evidence, safety invariants, alignment schema, similarity | 71 passed, 2 deselected, 2.41s | Original disk-IPC HTTP test and LABEL harness test excluded from this first selection |
| M2: 16 further pure/core suites, including numbers, guard, entities, parser, alignment, diff and AEDD unit tests | 1,289 passed, 2 deselected, 35.69s | Parser multiprocessing and harness file-overwrite tests excluded |
| M2: the original LABEL dev-case test | 1 passed, 0.04s | Ran later unchanged, entirely in process |
| M2 total above | 1,361 distinct official test cases passed | Not the full claimed 1,520 suite; 24/25 new change-evidence cases executed directly |
| SEC15B broad selection | 1,371 passed, 3 runner failures, 8 deselected, 53.49s | Three inadvertent disk-IPC cases failed on Windows `<stdin>` spawn, not production assertions; boundary deviation disclosed above |
| SEC15B: those three cases with the read-only in-memory job adapter | 3 passed, 0.03s | Adapter bypasses IPC and is not counted as native worker verification |
| M2 direct harness, all 27 cases × 3 | 27/27 deterministic | 26 successful comparisons plus the expected `dev_over_budget` refusal, not 27 HTTP successes |
| Four direct LABEL dev cases | 1/1 typed and 1/1 character coverage on both sides, each | Verified via `quality(..., whole_node=False)` |

M2 additional EXECUTED checks:

- Actual production-generated MOVED and MOVED_AND_MODIFIED rows validated with `['MOVED']` and `['CONTENT_MODIFIED','MOVED']` respectively. Canonical label, ADDED/DELETED, UNCHANGED, RENUMBERED, MODIFIED, one-sided cross-type/N4-2 cases were covered by the direct acceptance tests. Independently constructed all three restructuring relation/marker types and validated them, in addition to the eight original negative invariant checks.
- Frozen M2 `b3-v2` fixture validated. Four actual `b3-v1` payloads generated by the SEC15B/base-schema worktree (money, raw-case label, negation, and addition cases) validated in the M2 schema across an explicitly UTF-8 pipe. The official derived v1 fixture test also passed.
- Captured `check_compact_size()`'s actual serializer bytes, compared to `serialize_structured_response()`, and posted the same payload through the actual FastAPI structured-text route with only the disk worker transport replaced by an in-memory job call: HTTP 200, **3,882 bytes**, all three byte strings identical. Replace anchors and null label changes were omitted. This is a wire/route/size-check verification, not real worker IPC or the package's different 11,367-byte case.
- All 22 M2 file patches, including FOUR untracked additions, were assembled in memory and independently passed `git apply --check` on final SEC15B, exit 0. Patch SHA-256: `dc71c8769d6be41191987e709f4fffb3cb0a1e8d5ee1dadc587a627beb0f6964`. No patch was applied, and no combined implementation regression is claimed.

### SEC15B real Windows resource probes (no PDF/job files)

Each child ran the reviewed extractor via `python -B -c`. The parent created a real 128 MiB Job Object and ASSERTED successful assignment before sending a start byte and the PDF over a pipe. It queried `JobObjectExtendedLimitInformation.PeakProcessMemoryUsed` before closing the job. Thus these are private-commit measurements, not mislabeled RSS. They verify extractor/OS behavior; they do not replace native production IPC/HTTP timing measurements.

| Input / existing builder | Observed outcome | Child elapsed | Peak private commit |
|---|---|---:|---:|
| Early 160 MiB allocation under 128 MiB cap | MemoryError | 0.430s | 29.28 MiB |
| 8-page A4 image-heavy, 69.6 MB inflated images | OK, 8 pages, all 8 text lines, 192 chars | 0.370s | 29.20 MiB |
| Per-glyph valid, 5 × 1,200 glyphs | OK, 5 pages, 6,040 extracted chars | 0.958s | 61.24 MiB |
| Nested Flate, 40 MiB | PDFResourceLimitError | 0.370s | 92.65 MiB |
| RunLength, 40 MiB | PDFResourceLimitError | 0.527s | 91.42 MiB |
| ToUnicode 1→200 expansion | PDFResourceLimitError (200k decoded-char ceiling) | 0.347s | 60.62 MiB |
| Non-painting `re n` × 110k | PDFResourceLimitError | 2.372s | 62.74 MiB |
| Unpainted `re` × 110k | PDFResourceLimitError | 3.779s | 81.42 MiB |
| Painted `re f` × 100k | PDFResourceLimitError | 2.389s | 61.66 MiB |
| Deep Form XObject tree | PDFResourceLimitError (depth 16) | 0.403s | 29.57 MiB |
| Shallow-wide Form XObject fan-out | PDFResourceLimitError (10k calls) | 1.005s | 30.95 MiB |
| Expired preflight deadline | PDFExtractionTimeoutError | 0.418s | 60.21 MiB |
| 160 MiB Flate xref stream | MemoryError, memory chain detected | 0.399s | 105.71 MiB |
| Current bfrange residual fixture | OK, 1 page, 2 chars | 7.239s | 59.79 MiB |

The first three image/per-glyph/Flate controls and the later operator observations were separate bounded invocations; elapsed times include child import work. Every review-created child was waited/reaped and its Job Object closed. No production source limit was changed.

Additional EXECUTED SEC checks:

- Windows extended-limit structure size **144 bytes**, and all six required kernel32 functions have explicit `argtypes/restype`.
- The actual `worker_main()` exception logic, with in-memory pickle I/O: MemoryError and PdfminerException(MemoryError) produce `('invalid', PDFResourceLimitError(...))`; PdfminerException(OSError) produces `('failed', None)`; direct `raise_invalid_pdf()` preserves all three original exception objects.
- Actual `compare_pdf_files()` and `structured_job()` error propagation with memory-backed streams preserves `.side='new'`; single extraction maps to the resource exception without a side.
- Actual three PDF HTTP routes/services with an injected resource error in place of disk IPC return flat `422 PDF_RESOURCE_LIMIT_EXCEEDED`, exactly `error_code/detail`; two-file routes identify `new.pdf`.
- Installed pdfminer's `dup()` is reached from Form `subinterp()`; the override returns the same mutable budget object. The real shallow-wide and deep probes confirm the relevant caps. The explicit timeout exception remains distinct from the resource exception; inspected `app/main.py:44` maps WorkerTimeoutError to 504 PROCESSING_TIMEOUT and `:52` maps WorkerCrashedError to 500 PROCESSING_FAILED.

### Frontend checks

Executed actual TypeScript functions in Node with built-in type erasure and in-memory resolution of local imports. For `api.ts`, replaced only Vite's unavailable `import.meta.env` expression with an empty environment object in memory. No file was transpiled or rewritten.

- Code-point/UTF-16 astral safety: anchors at 0, interior 2, and end 5 around `📄 abc` passed exactly.
- Nested relation coverage: label wins over word edit, word edit wins over move, and the anchor inside the wider move span survives; reconstruction equals the original text.
- Marked user text and label tooltips were escaped; report `<img ... onerror>` injection remained escaped; export CSP remained `default-src 'none'; style-src 'unsafe-inline'`.
- Both b3-v1 and b3-v2 API responses normalize `relations=[]`, `routing_metadata=null`, and row `change_types/relation_ids/table_diffs=[]`.
- The real format-label report failure is M2-B2, not marked as a passing projection test.

Did not re-run complete Vitest, tsc build-mode, oxlint, Vite build, browser visual tests, or a full native disk-IPC/backend suite. These would create files/caches or require a broader execution surface. The package's 36/36 Vitest, typecheck/lint/build and full pytest totals are reported evidence only; there is no independent raw log of those complete invocations in this report. No browser rendering, POSIX kernel containment, dependency supply-chain audit, or new benchmark accuracy claim is implied.

## 4. Locked requirements and acceptance disposition

| Requirement | Disposition |
|---|---|
| SEC Layer A normal Windows cap, signatures, 144-byte structure | Verified by real low-cap subprocesses and direct checks |
| SEC N-B3 startup safety on setup failure | **FAIL: SEC-B1** |
| SEC I-SB-1 MemoryError/wrapped MemoryError vs OSError; direct extraction contract; side propagation | Focused checks pass; 422 service/route mapping verified with injected IPC result |
| SEC I-SB-2 shared counters, shallow-wide/deep XObjects | Focused checks pass |
| SEC I-SB-3 per-glyph valid control; timeout exception | Focused checks pass; 1.5M total-ops constant is disclosed/calibrated rather than silently reverting to 400k |
| SEC Layer B nested filters and image skip, Layer C Unicode/operator guards | Focused controls pass; no universal decoder/resource-bound proof claimed |
| SEC valid 2 × near-500k workload at unchanged production timeout | **FAIL: SEC-B2** |
| SEC original `<2s`/V2b rejection evidence | **Not closed: SEC-B2** |
| M2 canonical kappa, decision span names, one-sided labels/N4-2 | Focused tests pass |
| M2 seven-category marker combinations and relation markers | Positive coverage passes; **format precondition enforcement fails: M2-B1** |
| M2 normal producer accounting/sign/grouping ambiguity/INCOMPLETE_BUDGET behavior | Focused tests pass; schema-forged negative cases still accepted |
| M2 SDM-1 all eight invariants | Original negative examples pass; **invariant-4 empty-cell exception fails: M2-B3** |
| M2 wire-exact serializer/size check/route; defaults; actual v1 and frozen v2 compatibility | Focused checks pass within stated IPC substitution |
| M2 F-07.1–F-07.5, four direct LABEL dev cases | Direct acceptance checks pass |
| M2 projection priority, astral anchors, normalization, XSS/export CSP | Focused checks pass; **format-label visibility fails: M2-B2** |
| S1–S7 safety regressions | Official invariant suites pass in both selected worktrees |
| S8 future-stage heuristic floors | M2 defines shared fields; no claim that deferred M3/M5/M7/M8/M9 implementations were reviewed |
| Independent complete full pytest/frontend/build/Phase A rerun | Not performed; supplied evidence is distinguished from execution |

Other non-blocking observations: page decoded-char cap is disclosed in `.orchestration/known-issues.md`, but the SEC spec's requested README disclosure is absent from the reviewed README. The native-crash-after-refused-allocation 500 ambiguity is an explicitly recognized I-SB-1 residual; it is not incorrectly claimed to be solved by `PeakProcessMemoryUsed >= limit`. POSIX limit/watchdog behavior was inspected and failure-injected, but not executed on a POSIX kernel. No new dependency was introduced in either reviewed diff.

## 5. SHA-256 bindings and final identity verification

Every one of the package's **33** file hashes matched at initial verification and again after the tests. For the two AEDD JSON artifacts, independently verified **all 32 app hashes in each artifact** against its own worktree: **64/64 entries matched**. The SEC calibration's four recorded source hashes also matched. Matching a hash binds the reviewed bytes; it does not establish that every reported measurement satisfies its spec.

The verdicts apply only to the following bytes, the stated branches/base, and the locked authorities below. An implementation change requires a new binding and focused re-review.

### SEC15B artifacts

| File | SHA-256 | Verification |
|---|---|---|
| `app/core/config.py` | `5613e3af094af8024c1afafebbd304124f320ac70d5e1e6c9a90ebed27b74c27` | MATCH |
| `app/core/jobs.py` | `13656e9afa440b2a1544a728c0bace254d184d807231fbe4e56ce0e9ecd5f064` | MATCH |
| `app/core/worker.py` | `7e9359e46a4133d41e500df5d718201e2bc337a4d99dac23bda321ec356bcbd9` | MATCH |
| `app/extractors/pdf_extractor.py` | `4e97003f50cafa31fd8f75e79a63284e1f744ab73d940fc4bf12441c8ebf386c` | MATCH |
| `app/services/comparison_service.py` | `aa6c9a0c9c3c747f19abffab27a80ec1cd86b998d5048c029d1d2c125fe07746` | MATCH |
| `app/services/document_service.py` | `7003f671ac1412d6bb0c068bc055b86be4019e57bfca77a0773f63d67314f425` | MATCH |
| `app/services/structured_comparison_service.py` | `8a444c752add3b80eccba6119ec306a030b42263ce99009b064dc310c699d147` | MATCH |
| `tests/test_pdf_dos_hardening.py` | `4f911d18143bf118ddec6dff51acd56cfa0754eea39ec3cf82ddf4f3832c82ae` | MATCH |
| `.orchestration/runs/sec-f15-2b-calibration.json` | `e7fd46c5b6c0d1d7e8d2017b972b097c2a8312841cfa594a4e27c3f827dc8f53` | MATCH |
| `.orchestration/runs/after-sec15b-verify-final.json` | `19fda9581f05c9e9713e41f2248d1c1611df6599b858bf754d1d891fccbb08ec` | MATCH |


### M2 artifacts

| File | SHA-256 | Verification |
|---|---|---|
| `app/api/routes/structured.py` | `1aa178acd64357266c335316a0a904339bd94f32eaf9dd2c1c064d81ab27962d` | MATCH |
| `app/core/jobs.py` | `b367a76eafaf76e8123dc9be2f1d47de36c732c8e2f0b97bf9bf64142a3be070` | MATCH |
| `app/engines/clause_aligner.py` | `eb636c17d4d5907f23dc1d6273d6d6dba4a6af833f2dc792f197275ae2e30f6a` | MATCH |
| `app/engines/compact_alignment.py` | `0a72ebbacadb807ea308299980308ac577c3446dc09e0b85f73f5b4f3579c776` | MATCH |
| `app/engines/entity_delta.py` | `cc27cc57de9f5df65a2b88960c5f3aded32836551e97b1daea3299787fd06009` | MATCH |
| `app/engines/entity_extractor.py` | `5215eaedcf75ac565a57e7548d4d015a95b4acd6cb5ac9a2ddca115a9c0c2480` | MATCH |
| `app/engines/similarity.py` | `2824d5e3a14a3ea4c7b53dcb469d93a546a21cbc61241aefa05850d13dfaf629` | MATCH |
| `app/engines/text_diff.py` | `f82c004ed6b6edb06c67a516d6e49300aac58accc92aa70eb6906ab5543c1cab` | MATCH |
| `app/schemas/alignment.py` | `1de0d827a3f79c46bcd91224ad83163d832dfd6f07e25177ea5378c045e0159f` | MATCH |
| `frontend/src/api.ts` | `5dc247100ee45678f08e81e58c58f531dcc98322d8984418465e095a41993256` | MATCH |
| `frontend/src/components/DiffPane.tsx` | `1e6282e48b176954d918021570b3d572c0a8e816b46dec79b37c6fac0ac546c9` | MATCH |
| `frontend/src/evidence.ts` | `14101e2845707c7f2b33d7658509fda640b17efd09c3f3f8d568dc8515178d23` | MATCH |
| `frontend/src/evidence.test.ts` | `41f7c6f7964f783058bfd188a831bccfe81efa32190056dea942b149f61f33b4` | MATCH |
| `frontend/src/index.css` | `2bc33aac8f14c9d1fa090708a2c4f4cf63f7dd01f33574b61f1c1caa8440b950` | MATCH |
| `frontend/src/report.ts` | `eb6e067798055f7171da21b9758c9b2291f2188284211e4f9cdbf2cefb8d8234` | MATCH |
| `frontend/src/report.test.ts` | `f1a1d02b9eb5a5da2f2109951b7a5875ddd03f1fa215875f9f1c5d8d73682184` | MATCH |
| `frontend/src/semanticStage.test.tsx` | `c0a404de4eb9737980f856f71b76f6507fd0af1256b5ffe30b391ba09d0ae057` | MATCH |
| `frontend/src/types.ts` | `9d07049a870da67c8e240d8354e28e710a45b75ab295ffe844b36c96f5a921d7` | MATCH |
| `tests/fixtures/b3_v2_m2_frozen.json` | `cd46d486eb8d3235815adb5ac757e507b9a69be326df47ca96f2d8fb9b71ea14` | MATCH |
| `tests/test_change_evidence.py` | `fc5bd302239ad7706d276da694f09dd85d7029c45da972a98ab374d877e97ccf` | MATCH |
| `tests/test_comparisons_api.py` | `35c3d6c0b5dd9e6ae8f212b626263745541326b96e582aa087d8d8286678afc3` | MATCH |
| `tests/test_structured_jobs.py` | `50162647ab082a5844e66f80bd66b63a80233dd3c85b46b07a87d70193d675f2` | MATCH |
| `.orchestration/runs/after-m2-verify.json` | `c9ed5103b9effb6e0b6f613a7c1c66bb7270bf74a3ac9a81e8ee56d3ab750089` | MATCH |


### Authorities and supporting reproduction source

| File (SEC worktree) | SHA-256 |
|---|---|
| `.orchestration/prompts/CODEX-SEC15B-M2-REVIEW-PACKAGE.md` | `30041f53470b807217657c6c8928f801dc39378dd0905c471d09b42813187d87` |
| `.orchestration/specs/SEC-F15-2B-pdf-dos-hardening-spec.md` | `e7c052d74c803911b16f9b75ca3c3ba38a2cee3a82220e40cef54cd2d179c790` |
| `.orchestration/specs/SHARED-DATA-MODEL.md` | `7e3308682434743632677cd2bf998c552b9b64603b0442f9b744d6230748bf56` |
| `.orchestration/specs/M2-P2a-spec.md` | `e25406e79bf5a4c47ad1a3515894b640673dade38775b00ddfeac9799a36cf46` |
| `.orchestration/reviews/REV4-delta-challenge-claude.md` | `0240eb8ec9a910ece43d9378752a1b02a9a5b9356c6e37eabe39df1669972962` |
| `.orchestration/decisions.md` | `33a29d5513e506d5ce8b2d65f5895ba18ea8da7fc223a9d6adb2c4f0ab842e60` |
| `.orchestration/repro/calibrate_sec15b_memory.py` | `2fba8c576560d3463523e5bfe2880494109e4565f3ed4005628f670b4f909358` |


### Regenerated near-limit fixture bindings

| Fixture | SHA-256 |
|---|---|
| 94-page old PDF, seed 20261201, variant 0 | `a723bb02ea30b34adc8df3ce53964aaa2b1baa33631f4bc75b9b7316856b7095` |
| 94-page new PDF, seed 20261201, variant 1 | `7a0800e2f057e8efe2f0b3ce25ec7c12a58f1db5730d5b23bb3dddeacb2be2fc` |

Both were regenerated in memory from the bound calibration source; neither fixture was written to disk. Final report verification checks the explicit verdicts, five blocking finding IDs, evidence sections, all package hash bindings, and final sentinel. No production correction was attempted during review.

Outstanding risk: cap setup failure can run an uncapped worker; the production near-limit criterion is not met; M2 can validate contradictory format/table evidence and hide legitimate label-format changes. Full native IPC/frontend builds and POSIX runtime checks remain outside the independently executed evidence.

AEDD-DONE
