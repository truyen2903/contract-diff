# Technical Specification — SEC-F15.2-B (Revision 4): Multi-Layer PDF Resource-Isolation & DoS Hardening

- **Revision ID:** `rev4`
- **Previous Revision:** `.orchestration/specs/snapshots/rev3/SEC-F15-2B-pdf-dos-hardening-spec.md` (`b6487a440b32`)
- **Depends On:** `SEC-F15.2-A` (`c55d2bb3ed8b`, APPROVED — requires `page.close()` active before calibrating OS memory cap!)
- **Author:** Antigravity (Master Orchestrator)
- **Approval Status:** `RESOLVED_PENDING_REVIEW` (delta re-review by Claude Code)
- **Change Log (Rev 3 → Rev 4):**
  - Resolves **`R3-SB-1` (HIGH)**: Stream-decompression fast-reject strictly **excludes `/Subtype /Image` XObjects** (and any stream not decoded during text/layout extraction) so legitimate image-heavy contracts (e.g., 8 A4 grayscale Flate pages = 69.6 MB inflated images) succeed HTTP 200 without false rejection!
  - Resolves **`R3-SB-2` (HIGH)**: Makes **Layer A (OS Process Isolation + Memory Cap + Wall-Clock Deadline)** the true security guarantee covering ALL library calls including `count_pdf_pages()` (`PDFDocument()`), multi-filter chains (`/FlateDecode`×2 `913 B → 416 MiB`), `/RunLengthDecode` (`3.1 MB → 3,055 MiB`), Flate xref streams (`292 KB → 606 MiB`), and `/ToUnicode` `bfrange` CMap loads (`772 B → 570 MiB / 6.5s`), with Layer B honestly documented as a best-effort multi-filter fast reject + explicit residual list!
  - Resolves **`R3-SB-3` (HIGH)**: Moves operator counting & deadline checking into the **`PDFPageInterpreter` loop** (`_BudgetedPageInterpreter`, counting every PDF operator including `re`, `n`, path ops, AND `Do` Form XObject recursion depth + total invocations) instead of painting-only device callbacks (which `2M × re n`, `1M × re`, and `10^6 Do` bypassed with `0` callbacks!).
  - Resolves **`N-B1`**, **`N-B2`**, **`N-B3`**, and **Single Error Contract**: Single unambiguous calibration formula over heaviest valid *structured* 500k PDF job, distinct POSIX `RLIMIT_AS` vs Windows Job Object commit semantics, explicit `ctypes` `argtypes`/`restype` + startup handshake event closing the `start()→AssignProcessToJobObject` race window, disclosed 200k per-page decoded-char ceiling, and ONE unified HTTP failure contract!

---

## 1. Threat Model & Defense-in-Depth Architecture

No single parser counter (file size, page count, glyph count, char count, or paint callback) can stop all PDF resource-exhaustion attacks. Therefore `SEC-F15.2-B` enforces **three distinct, honestly scoped layers**, where **Layer A is the unconditional OS containment guarantee** and **Layers B & C are deterministic fast-rejects**:

| Attack Vector | Measured Unprotected Impact | Primary Containment Layer | Fast-Reject Layer | Residual Scope Disclosure |
|---|---|---|---|---|
| **V1a:** Single/nested Flate or `RunLengthDecode` content/form stream bomb | `913 B → 416 MiB`; `3.1 MB → 3,055 MiB` | **Layer A** (OS process memory cap) | **Layer B** (bounded multi-filter stream decode on non-image streams) | — |
| **V1b:** Malicious Flate `/XRef` or `/ObjStm` stream decoded during `PDFDocument()` (`count_pdf_pages`) | `292 KB → 606 MiB` | **Layer A** (OS process memory cap + wall-clock kill; wraps `count_pdf_pages`!) | None before `PDFDocument()` | **Explicit residual:** decoded inside `pdfminer` `PDFDocument.__init__`; strictly contained by Layer A |
| **V2a:** ToUnicode `1→200` glyph expansion (`8k glyphs → 1.6M chars`) | `141 MiB` (`~1,985 B/char` in pdfplumber) | **Layer A** | **Layer C** (`len(font.to_unichr(cid))` + `(cid:N)` fallback — CLOSED in Rev 3!) | Disclosed (`N-B2`): single page `> 200k` chars rejected even within 500k doc cap |
| **V2b:** Huge `/ToUnicode` `bfrange` table at font load (`772 B`) | `570 MiB` & `6.5s` before any operator | **Layer A** (OS memory cap + 30s kill) | None before font CMap parse | **Explicit residual:** allocated inside `pdfminer` CMap parser; strictly contained by Layer A |
| **V3:** Non-painting operator bombs (`2M × re n`, `1M × re`, `1.7 KB / 10^6 Do` XObject fan-out) | `52–90s` CPU, `598 MiB` RAM, **0 device callbacks** | **Layer A** (OS memory cap + 30s kill) | **Layer C** (`_BudgetedPageInterpreter` operator + `Do` depth/call + deadline loop!) | — |
| **Legitimate Control:** 8 A4 pages with 2480×3508 grayscale Flate images (`69.6 MB` inflated) + text | `0.05s`, baseline RAM | Passes Layer A effortlessly | **Layer B skips `/Subtype /Image` streams!** | Must return **HTTP 200** with full extracted text! |

---

## 2. Exact Layered Controls

### 2.1 Layer A — OS Process Isolation, Memory Cap & Startup-Safe Worker Lifecycle (`app/core/worker.py`) — **THE SECURITY GUARANTEE**
Runs around the **ENTIRE** PDF/comparison worker job (including `count_pdf_pages()`, `pdfplumber.open()`, layout extraction, and structured comparison!).

1. **Single Unambiguous Empirical Calibration Formula (`N-B1`, `M9-4`):**
   - With `SEC-F15.2-A` (`page.close()`) active, measure peak private working set (Windows) / peak RSS + `VmPeak` (POSIX) across the **heaviest valid job**: full `/api/v1/comparisons/structured/pdf` comparison of two valid `500,000`-character multi-page PDFs (plus 8-page image-heavy valid PDF).
   - **Windows (`MAX_WORKER_MEMORY_BYTES`, Job Object process commit limit):**
     $$\text{MAX\_WORKER\_MEMORY\_BYTES} = \text{ceil}_{64\,\text{MiB}}\!\big(\max(768\,\text{MiB},\; 2.5 \times \text{measured\_structured\_500k\_peak\_private\_bytes})\big)$$
   - **POSIX (`MAX_WORKER_AS_BYTES` vs RSS watchdog, fixing `N-B1`):**
     Because `resource.RLIMIT_AS` caps **virtual address space** (which includes shared libraries/mmap and is typically larger than physical RSS), calibrate `MAX_WORKER_AS_BYTES = ceil_64MiB(max(1536 MiB, 2.5 * measured_structured_500k_vmpeak_bytes))` for `RLIMIT_AS`, **AND** run a lightweight parent-side RSS polling watchdog (every `100 ms` reading `/proc/<pid>/statm` / `psutil`-free stdlib) that kills the worker if physical RSS exceeds `MAX_WORKER_MEMORY_BYTES`!
   - Record exact calibration measurements, OS/Python version, and chosen constants in `.orchestration/runs/sec-f15-2b-calibration.json`.
2. **Windows Job Object Implementation (`N-B3` — Strict `ctypes` Signatures & Zero Startup Race Window):**
   - Explicitly declare `argtypes` and `restype` for `CreateJobObjectW`, `SetInformationJobObject`, `AssignProcessToJobObject`, `OpenProcess`, `CloseHandle`, `QueryInformationJobObject` using `wintypes.HANDLE` / `ctypes.c_void_p` and `ctypes.c_size_t` (64-bit safe struct alignment verified by unit test on Windows!).
   - Configure `JOBOBJECT_EXTENDED_LIMIT_INFORMATION` with `JOB_OBJECT_LIMIT_PROCESS_MEMORY | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (`ProcessMemoryLimit = MAX_WORKER_MEMORY_BYTES`).
   - **Eliminate startup race window (`N-B3`):** Pass a lightweight `spawn_context.Event()` (`ready_event`) to `worker_main`:
     1. `worker_main` immediately calls `if not ready_event.wait(timeout=5.0): os._exit(2)` **BEFORE** opening `job_path` or importing `pdfminer`/`pdfplumber`!
     2. Parent calls `process.start()` → `AssignProcessToJobObject(job_handle, process_handle)` → `ready_event.set()`!
     3. Zero untrusted PDF bytes can EVER be opened before the Job Object memory cap is active!
   - Close `job_handle` unconditionally inside `release_worker()` (guaranteed cleanup even on timeout/crash).
3. **Single Unified Error Contract (Zero Ambiguity!):**
   - Define `class PDFResourceLimitError(ValueError): pass` in `app/extractors/pdf_extractor.py`, re-exported in `app/core/jobs.py`, included in `DOCUMENT_ERRORS` / `expected_errors`, mapped uniformly to **HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED`**!
   - Inside `worker_main`: catch `MemoryError` → return `("invalid", PDFResourceLimitError("Tệp PDF vượt quá giới hạn bộ nhớ xử lý"))` → **HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED`**!
   - If the OS Job Object or POSIX RSS watchdog kills the worker due to memory exhaustion before Python raises `MemoryError` (detected via `QueryInformationJobObject` `JobObjectBasicAccountingInformation` / `PeakProcessMemoryUsed >= limit` on Windows, or RSS watchdog flag on POSIX): parent maps this deterministically to **HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED`** (NOT ambiguous 500 vs 422!).
   - Wall-clock deadline expiry remains **HTTP 504 `PROCESSING_TIMEOUT`** (`WorkerTimeoutError`).
   - Non-OOM unexpected worker crash remains **HTTP 500 `PROCESSING_FAILED`** (`WorkerCrashedError`).

### 2.2 Layer B — Non-Image Bounded Multi-Filter Stream Fast-Reject (`app/extractors/pdf_extractor.py`, Resolves `R3-SB-1`, `R3-SB-2`)
- Helper `_bounded_decode_stream(raw_data, filters, max_stream_bytes=32_000_000, remaining_total=64_000_000)`:
  - Iterates the **entire filter chain** (`filters` list, handling nested `/FlateDecode` ×2, `/RunLengthDecode`, `/ASCII85Decode`, `/ASCIIHexDecode`, `/LZWDecode`!), capping output after **EVERY** filter stage at `min(max_stream_bytes, remaining_total)` using streaming `zlib.decompressobj().decompress(chunk, max_length=...)` and bounded decoders!
  - **CRITICAL (`R3-SB-1`):** Applied **STRICTLY** to streams decoded during text/layout extraction (page `/Contents`, `/Subtype /Form` XObjects, `/ToUnicode` & font streams). **NEVER** applied to `/Subtype /Image` XObjects! (If `stream.attrs.get("Subtype") == LITERAL_IMAGE`, skip completely — 0 bytes decoded, 0 bytes charged!)
  - **Honest scope:** Documented as a **best-effort fast-reject** that catches single/nested Flate & RunLength content/form bombs in `< 0.1s` and `< 1 MiB` scratch RAM; `/XRef`, `/ObjStm`, and `bfrange` CMap loads are explicitly documented residuals guaranteed by Layer A!

### 2.3 Layer C — Interpreter-Loop Operator Counter, XObject Recursion Cap & Decoded-Unicode Budget (`app/extractors/pdf_extractor.py`, Resolves `R3-SB-3`, `SEC-3`, `N-B2`)
- Before calling `page.extract_text()` / `page.extract_text_lines()` on each page, run a single lightweight pre-flight pass using `_BudgetedPageInterpreter(rsrcmgr, _BudgetedUnicodeDevice)` over `page.page_obj`:
  1. **Interpreter-loop operator counting (`R3-SB-3`):** Override `PDFPageInterpreter.execute(streams)` (the central operator dispatch loop in `pdfminer.pdfinterp` — verified in `pdfminer.six 20260107`) so **EVERY executed PDF operator** (including non-painting `re`, `n`, `m`, `l`, `c`, `q`, `Q`, `cm`, `Do`, `Tj`, `TJ`) increments `self.page_ops` and `self.total_ops`!
     - Exceeding `MAX_PDF_PAGE_OPS = 100_000` or `MAX_PDF_TOTAL_OPS = 400_000` immediately raises `PDFResourceLimitError`!
     - **Form XObject `Do` cap (`R3-SB-3`):** Override `do_Do()` to enforce `xobject_depth <= MAX_PDF_XOBJECT_DEPTH (16)` AND `xobject_calls <= MAX_PDF_XOBJECT_CALLS (10_000)`! (Defeats `1.7 KB / 10^6 Do` fan-out in `< 0.05s`!)
     - **Deadline polling inside interpreter loop (`R3-SB-3`):** Every `1,024` operators, check `if deadline and time.monotonic() > deadline - 1.0: raise PDFResourceLimitError("Quá thời gian tiền kiểm tra PDF")`!
  2. **Decoded-Unicode character ceiling (`SEC-3` — CLOSED in Rev 3, `N-B2` disclosed):** Inside `_BudgetedUnicodeDevice.render_char()`, accumulate `len(font.to_unichr(cid))` (fallback `len(f"(cid:{cid})")` on `PDFUnicodeNotDefined`). Abort with `TextTooLongError` / `PDFResourceLimitError` if page decoded chars exceed `min(remaining_chars + 65_536, MAX_PDF_PAGE_DECODED_CHARS = 200_000)`. *(Explicitly disclosed in `README.md` & `known-issues.md`: a single ultra-dense page `> 200,000` chars is refused to bound per-page `pdfplumber` allocation even though total document cap is `500,000`.)*

---

## 3. Isolated Verification & Acceptance Criteria

All tests in `tests/test_pdf_dos_hardening.py` execute inside **real isolated `run_in_worker` subprocesses** with bounded test caps (never risking host RAM!) asserting wall-clock time, peak memory, AND exact HTTP status/error code:
1. **Legitimate image-heavy control (`R3-SB-1`):** 8-page A4 PDF with 2480×3508 grayscale Flate image (`69.6 MB` inflated) + text line per page → **HTTP 200**, all 8 text lines extracted intact, `< 2.0s`!
2. **V1a nested Flate (`913 B → 416 MiB`) & `RunLengthDecode` content bomb (`R3-SB-2`):** Rejected in `< 2.0s` with **HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED`** and peak worker RSS `< 128 MiB`!
3. **V1b Flate `/XRef` bomb (`292 KB → 606 MiB`) & V2b `772 B` `bfrange` CMap bomb (`R3-SB-2` / `R3-SB-3`):** Contained by **Layer A** (tested under a safe low test cap, e.g. `256 MiB`, in isolated worker!) → terminates cleanly with **HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED`**, zero leaked temp files or worker slots!
4. **V2a ToUnicode `1→200` ligature bomb (`8k glyphs → 1.6M chars`):** Rejected in `< 2.0s` with **HTTP 422** and peak worker RSS `< 128 MiB`!
5. **V3 non-painting bombs (`2M × re n`, `1M × re` unpainted, `1.7 KB / 10^6 Do` Form XObject fan-out, `100k` painted rects — `R3-SB-3`):** ALL FOUR rejected by `_BudgetedPageInterpreter` in **`< 2.0s`** with **HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED`** and peak worker RSS `< 128 MiB`!
6. **Layer A calibration & startup-window test (`N-B1`, `N-B3`, `M9-4`):**
   - Synthetic early-allocating worker job proves memory limit is active BEFORE job runs (zero race window!).
   - Valid `500,000`-char multi-page PDF structured comparison succeeds **HTTP 200** comfortably under calibrated `MAX_WORKER_MEMORY_BYTES`, with exact peak RSS logged!
7. Zero regressions on `contract_old.pdf` / `contract_new.pdf`, `tests/test_safety_invariants.py`, full pytest, `14/14` Phase A compat, `27/27` harness, Gate 6 `APPROVED`.
