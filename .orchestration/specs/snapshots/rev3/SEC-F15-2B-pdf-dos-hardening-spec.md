# Technical Specification — SEC-F15.2-B (Revision 3): Deep PDF Resource-Bomb & Process-Isolation Hardening

- **Task ID:** `SEC-F15.2-B` (split from `SEC-F15.2` per `DEC-SEC15-SPLIT-20261201` & Claude Package #02 `SEC-2`, `SEC-3`, `SEC-4`, `M9-4`)
- **Depends On:** `SEC-F15.2-A` (requires verified `page.close()` first so maximum-size legitimate PDFs fit comfortably inside the worker RAM cap — resolves `M9-4`!)
- **Author:** Antigravity (Master Orchestrator)
- **Status:** `RESOLVED_PENDING_REVIEW` (awaiting Claude Revision 3 Design Re-Challenge)

---

## 1. Threat Model & Measured Attack Vectors (Claude Package #02 `SEC-2`, `SEC-3`)

Every vector below was empirically measured against `pdfplumber 0.11.10` / `pdfminer.six 20260107`:

| Vector | Attack Mechanism | Measured Impact (Unprotected) | Why Layer 1 / Raw Glyph Count Alone Fails |
|---|---|---|---|
| **V1 — Compressed Stream Inflation (`SEC-2`)** | 299 KiB FlateDecode stream containing 1 glyph + huge whitespace/padding | **602 MiB peak RSS** inside `pdfminer/pdftypes.py:328` (`zlib.decompress`) BEFORE any operator executes | `zlib.decompress(data)` inflates entire stream into RAM before text extraction or glyph counting begins |
| **V2 — ToUnicode Glyph Expansion (`SEC-3`)** | Custom `/ToUnicode` CMap mapping 1 CID → 200 Unicode characters (`8,000` glyphs → `1,600,099` chars) | **141 MiB** for 8k glyphs (~1,985 B & ~0.12 ms per char in pdfplumber; 1.1M glyphs → ~2.1 GiB & 130s) | Counting CIDs instead of `len(to_unichr(cid))` misses 200× expansion |
| **V3 — Non-Text Vector-Operator Bomb (`SEC-2`)** | 3 KiB PDF containing `100,000` rectangle/path operators (`re`/`S`/`f`) and **0** glyphs | **398 MiB peak RSS** and **51.7s CPU** (> 30s timeout!) | Zero text glyphs emitted; bypasses every text-only cap |
| **V4 — Worker Memory Amplification (`M9-4`)** | `worker.py:3` currently imposes ZERO OS memory limit on spawned workers | Runaway worker can threaten host RAM | Without OS limit, malicious/corrupt PDF can OOM before 30s timeout |

---

## 2. Layered Technical Controls

### 2.1 Layer A — OS-Level Worker Process Memory Cap (`app/core/worker.py`, Resolves `SEC-2`, `M9-4`)
- **Empirical sizing rule (`M9-4`):** FIRST measure peak worker RSS of a valid maximum-size `500,000`-char multi-page PDF **with `SEC-F15.2-A` `page.close()` active** (never guessing blindly!). Set `MAX_WORKER_MEMORY_BYTES` with explicit safety margin above the measured max valid PDF peak (e.g., `max(768 MiB, 2.5 * measured_500k_peak_rss)`, default target `1 GiB` ONLY IF measured valid 500k PDF peak with `page.close()` is `< 400 MiB`, otherwise calibrate empirically and document exact measurement!).
- **Enforcement mechanism (zero external dependencies):**
  - **POSIX:** `resource.setrlimit(resource.RLIMIT_AS, (limit, limit))` inside `worker_main` before loading `job_path`.
  - **Windows:** Parent creates an anonymous Job Object (`CreateJobObjectW`), configures `JOBOBJECT_EXTENDED_LIMIT_INFORMATION` (`JOB_OBJECT_LIMIT_PROCESS_MEMORY | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), assigns spawned worker handle via `AssignProcessToJobObject` immediately after `process.start()` (and closes job handle in `release_worker()`!).
  - **Failure contract:** A worker exceeding `MAX_WORKER_MEMORY_BYTES` fails fast (MemoryError / terminated by OS) → parent cleanly releases slot, cleans temp dir, and returns deterministic HTTP 500 `PROCESSING_FAILED` (or HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED` if `MemoryError` caught inside worker) without risking host stability!

### 2.2 Layer B — Pre-Inflation Decompressed Stream Size Cap (`V1`, Resolves `SEC-2`)
- Before calling `pdfplumber.open()` on a PDF file, scan raw PDF object streams with a bounded streaming `zlib.decompressobj()` helper (`check_pdf_stream_budgets(file_stream, max_stream_bytes=32_000_000, max_total_decompressed_bytes=64_000_000)`):
  - Iterates `PDFParser` / `PDFDocument` indirect objects (`xrefs`), inspecting compressed `/FlateDecode` streams via incremental `decompressobj.decompress(chunk, max_length=...)` in `64 KiB` chunks!
  - The instant any single stream inflates past `32 MiB` OR cumulative decompressed bytes across the PDF exceed `64 MiB`, abort immediately in **< 64 KiB scratch RAM** and raise `PDFResourceLimitError` (mapped to HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED`!).
  - Defeats the `299 KiB → 602 MiB` FlateDecode bomb in milliseconds and `< 1 MiB` RAM BEFORE `pdfminer` ever calls unbounded `zlib.decompress()`!

### 2.3 Layer C — Decoded-Unicode Length & Vector-Operator Budget Device (`V2` & `V3`, Resolves `SEC-2`, `SEC-3`)
- Implement a lightweight streaming `pdfminer` `PDFDevice` + `PDFPageInterpreter` pre-flight check per page (running before `page.extract_text()` / `page.extract_text_lines()`):
  1. **Decoded Unicode character budget (`V2` / `SEC-3`):** Override `render_char` to accumulate `len(font.to_unichr(cid))` (using fallback length `len(f"(cid:{cid})")` if `PDFUnicodeNotDefined`!), NEVER raw CID count!
     - Derive hard per-page decoded-char ceiling from remaining `max_text_chars` AND measured pdfplumber memory cost (`~1,985 B/char` -> e.g. `min(remaining + 65_536, MAX_PDF_PAGE_DECODED_CHARS = 200_000)` so a single page NEVER triggers multi-gigabyte pdfplumber allocation!).
  2. **Non-text graphics/vector operator budget (`V3` / `SEC-2`):** Override `paint_path()` and `render_image()` on the same `PDFDevice` to count graphics/path/rect operators per page (`MAX_PDF_PAGE_GRAPHICS_OPS = 25_000`) and cumulatively across the PDF (`MAX_PDF_TOTAL_GRAPHICS_OPS = 100_000`)!
     - Defeats the `3 KiB / 100,000-rect` bomb (`398 MiB / 51.7s`) in `< 0.5s` and `< 5 MiB` RAM with deterministic HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED`!
  3. **Deadline-aware extraction:** Pass worker remaining deadline into the streaming device; if `time.monotonic() > deadline - 1.0`, abort cleanly instead of spinning until hard `SIGKILL`!

---

## 3. Controlled Verification & Acceptance Criteria (Resolves `SEC-4`)

1. **`tests/test_pdf_dos_hardening.py` (all tests execute inside real `run_in_worker` subprocesses asserting BOTH wall-clock time AND peak RSS / exit status!):**
   - **V1 FlateDecode bomb (`299 KiB` compressed inflating `> 64 MiB`):** terminates in `< 2.0s` with HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED` and worker peak RSS `< 128 MiB` (verified vs unprotected `602 MiB`!).
   - **V2 ToUnicode ligature bomb (`8,000` glyphs × 200 chars = `1.6M` decoded chars):** aborts in `< 2.0s` with HTTP 422 `TEXT_TOO_LONG` / `PDF_RESOURCE_LIMIT_EXCEEDED` and worker peak RSS `< 128 MiB`.
   - **V3 Vector-operator bomb (`3 KiB`, `100,000` rectangles, `0` glyphs):** aborts in `< 2.0s` with HTTP 422 `PDF_RESOURCE_LIMIT_EXCEEDED` and worker peak RSS `< 128 MiB` (verified vs unprotected `51.7s / 398 MiB`!).
   - **V4 OS Worker Memory Cap (`M9-4`):**
     - Synthetic memory-allocating worker job exceeding small test cap fails cleanly without hanging or leaking temp files.
     - **Maximum-size valid `500,000`-char PDF** succeeds HTTP 200 comfortably under the calibrated `MAX_WORKER_MEMORY_BYTES` cap (empirical peak RSS logged!).
2. Zero regressions on all real PDF fixtures (`contract_old.pdf`, `contract_new.pdf`), full pytest, `14/14` Phase A compat, `27/27` harness.
