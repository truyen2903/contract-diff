# ContractDiff architecture

ContractDiff compares Vietnamese contract versions from pasted text or uploaded
PDFs. The default local setup runs a React frontend and a FastAPI backend.
The browser sends relative `/api` requests through Vite's same-origin proxy.
See the [local setup](../README.md), [API client](../frontend/src/api.ts) and
[Vite configuration](../frontend/vite.config.ts).

## API and worker

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/health` | Health check. [Route](../app/api/routes/health.py) |
| `POST /api/v1/comparisons/structured/text` | Compare two pasted texts as JSON with `old_text` and `new_text`. [Route](../app/api/routes/structured.py) |
| `POST /api/v1/comparisons/structured/pdf` | Compare multipart `old_file` and `new_file` PDF uploads. The UI uses this route and the structured text route. [Route](../app/api/routes/structured.py) |
| `POST /api/v1/comparisons/text` and `POST /api/v1/comparisons/pdf` | Legacy comparison responses. [Routes](../app/api/routes/comparisons.py) |
| `POST /api/v1/documents/extract` | Extract a single uploaded PDF. [Route](../app/api/routes/documents.py) |

The API caps request bodies and validates PDF uploads before handing off to a
spawned worker. The structured service validates the worker's result against
the response schema before serialization. The response includes both document
trees, alignments, review signals, warnings and processing status. PDF results
may carry source geometry. [API setup](../app/main.py),
[upload validation](../app/services/document_service.py),
[structured service](../app/services/structured_comparison_service.py),
[response schema](../app/schemas/alignment.py),
[additive API changes](API-ADDITIVE.md).

SEC15B resource containment lives in the worker. The parent limits concurrent
jobs, copies uploads to temporary files, enforces a shared deadline, and cleans
up the worker and temporary directory. On Linux, the worker installs address
space and data segment limits before reading the job. The parent requires
positive RSS telemetry before releasing the worker and monitors memory during
execution. The child verifies peak RSS before publishing a successful result.
Failures in required Linux telemetry fail closed. A process-attached close
guard coordinates watchdog operations with process closure and retains terminal
close failures. Windows requires the configured Job Object before releasing the
worker. [Worker](../app/core/worker.py), [limits](../app/core/config.py).

## Extraction, alignment and review

1. The structured job wraps pasted text as one logical page. For digital PDFs
   it uses pdfplumber and pdfminer to extract text lines and page geometry with
   decoding and extraction limits. Layout cleanup and the contract parser
   produce articles, clauses, other text blocks and supported table grids.
   Source spans retain page provenance and mapping precision.
   [Jobs](../app/core/jobs.py), [PDF extractor](../app/extractors/pdf_extractor.py),
   [layout cleanup](../app/extractors/layout_cleaner.py),
   [contract parser](../app/parsers/contract_parser.py).
2. The router can take a shortcut for identical input or pairs that pass its
   checks. Otherwise the clause aligner scores candidates under a work budget.
   The compact result builder computes local text edits and table diffs, and can
   recover moves and split or merged relationships. Table alignment pairs rows
   and columns within matched grids and can recover some cross-node table
   matches. [Routing](../app/engines/diff_router.py),
   [clause alignment](../app/engines/clause_aligner.py),
   [result assembly](../app/engines/compact_alignment.py),
   [text diff](../app/engines/text_diff.py),
   [table diff](../app/engines/table_diff.py),
   [relationship recovery](../app/engines/relationship_recovery.py).
3. Rule-based entity extraction and comparison flag changes to amounts, dates,
   durations, percentages, obligations and references. Review rules also look
   for changed negation, unexplained numeric edits and structural risks. These
   priorities guide human review. If the semantic stage exhausts its budget,
   the result retains the available text differences and marks risk
   `UNASSESSED`. [Entity extraction](../app/engines/entity_extractor.py),
   [entity changes](../app/engines/entity_delta.py),
   [change guard](../app/engines/change_guard.py),
   [review priority](../app/engines/review_priority.py),
   [structural review](../app/engines/structural_review.py).

## EXPERIMENTAL OCR (Option A)

When system Tesseract and the Python OCR imports are available, the structured
PDF job automatically sends only pages with a detected image and empty
extracted text after NUL removal and whitespace trimming to **EXPERIMENTAL**
local OCR. Any page where the extractor returns non-empty text after NUL
removal and whitespace trimming (including a scan with a text-yielding stale
hidden OCR layer) bypasses **EXPERIMENTAL** OCR and stays on the digital path;
`DIGITAL_IMAGE_PAGES` lists it only when an image is also detected, without
inspecting image contents. The **EXPERIMENTAL** OCR bridge applies pair-level
limits, uses PDFium rendering and Tesseract, and attaches page and
critical-token review warnings.
**EXPERIMENTAL** OCR can be incomplete even when the comparison status is
`COMPLETE`. Scanned evidence requires review, including when OCR passes agree.
OCR subprocesses have separate containment, including one active child at a
time and Linux child resource limits. [OCR bridge](../app/extractors/ocr_bridge.py),
[OCR pipeline](../app/extractors/ocr/pipeline.py),
[OCR child containment](../app/extractors/ocr/sandbox.py),
[product limits](PRODUCT-LIMITS.md).

## Frontend views

- **Toàn văn** displays the full-document diff and can show aligned tables in
  context. **Song song** shows the selected item in old and new panes.
  **Gộp** shows inline edits for the selection, with a route back to **Song
  song** when inline evidence is insufficient. [View selection](../frontend/src/App.tsx),
  [full-document view](../frontend/src/components/FullDocumentView.tsx),
  [inline view](../frontend/src/components/InlineDiffView.tsx).
- **Overlay** uses the original files in the browser. pdf.js renders a PDF page
  only after the app checks the pair's page frames and matching evidence. The
  UI projects backend evidence boxes onto the page. [Overlay planning](../frontend/src/overlay.ts),
  [PDF rendering](../frontend/src/components/OverlayView.tsx).
- In **Song song** and **Gộp**, `AnalysisPanel` displays the selected aligned
  item's source-page indicator (**Nguồn trang**, or **Nguồn trang chưa có**
  when page evidence is unavailable) and a **Chi tiết** drawer with mapping
  precision (`Bằng chứng nguồn`) and change, entity and relation evidence.
  **Xuất báo cáo** prompts for confirmation before writing a standalone local
  HTML report containing contract text.
  [Analysis panel](../frontend/src/components/AnalysisPanel.tsx),
  [Evidence drawer](../frontend/src/components/EvidenceDrawer.tsx),
  [HTML report](../frontend/src/report.ts).
