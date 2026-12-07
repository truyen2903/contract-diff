# OCR in the comparison API (scanned PDFs)

Route: `POST /api/v1/comparisons/structured/pdf` (unchanged URL and fields; additive OCR fields only).
Code: `app/extractors/ocr_bridge.py`, hook in `app/core/jobs.py::structured_job`.

## Flow (inside the existing worker process)
1. `extract_pdf_lines` runs for every page exactly as before (text layer, line boxes, words).
2. Scanned candidates = pages with a page image and (almost) no text layer
   (`image_coverage > 0` and empty text, or `image_coverage >= 0.5` and < 50 chars: the existing
   `EMPTY_OR_SCANNED_PAGE` condition). Digital pages never reach OCR -> digital PDFs give byte-identical output.
3. `ocr.process_pdf(only_pages=candidates)` runs the OCR module's own detect logic per page:
   PDF_TEXT -> keep digital page; OCR / MIXED -> convert OCR lines/words to the `extract_pdf_lines` page
   structure (`text`, `line_boxes`, `line_words`, width/height). Bboxes are mapped from the OCR module's
   unrotated CropBox space to pdfplumber page points, top-left origin (same space as digital `layout_bbox`).
   Hybrid PDFs: digital and scanned pages mixed per page.
4. Parser, alignment, tables and entity evidence run unchanged; `attach_ocr_review` then adds review data.
OCR text is never corrected or guessed.

## Limits
- Existing: 15 MiB upload, `MAX_PDF_PAGES`, one worker budget `COMPARISON_TIMEOUT_SECONDS` (30 s), RLIMIT_AS.
- `OCR_MAX_PAGES_PER_REQUEST = 20` scanned pages (old + new): beyond -> HTTP 422 `OCR_PAGE_LIMIT_EXCEEDED`.
- OCR time budget `min(OCR_TOTAL_BUDGET_SECONDS=20, job deadline - OCR_RESERVE_SECONDS=5)`, split per side by
  page count. Running out -> `OCR_INCOMPLETE` (page + document warning, `ocr.processing_status="INCOMPLETE"`),
  never a hang.
- OCR errors / missing tesseract -> `OCR_FAILED` (+ `OCR_ENGINE_UNAVAILABLE`) warnings with a page-wide
  located `OCR_UNVERIFIED bbox=[...]`, never a 500.

## Warnings / review fields (all additive)
- `page_warnings[p]`: `SCANNED_PAGE_OCR`, `OCR_CONTENT_UNVERIFIED`, the OCR module's strings verbatim
  (`OCR_UNVERIFIED line=L word=W ...`, `OCR_UNVERIFIED bbox=[...] ...`, `LOW_CONFIDENCE`, ...),
  `OCR_LOW_QUALITY_PAGE`, `OCR_INCOMPLETE`.
- document `warnings`: `SCANNED_PAGES_OCR` (+ `OCR_CRITICAL_TOKEN_UNVERIFIED`, `OCR_LOW_QUALITY_PAGE`,
  `OCR_INCOMPLETE`, `OCR_FAILED`); `needs_review=true`.
- document `ocr_pages`, `ocr_lines` (page, line_index, text, bbox, `source`, `conf`, `min_conf`, words with
  bbox/conf/critical) and `ocr_evidence` (page, bbox, text, critical kind or `table_cell`, conf, the
  `OCR_UNVERIFIED` warning string, page raw offsets, owning `node_id`). Every OCR critical token
  (money, number, date, percent, negation, table cell) has an evidence entry.
- alignment rows touching OCR content: `OCR_CONTENT_UNVERIFIED` (+ `OCR_CRITICAL_TOKEN_UNVERIFIED`),
  `needs_review=true`. `category` keeps its meaning; an `UNCHANGED` OCR row is never reported without review.
- response `warnings` (includes `SCANNED_PAGES_OCR`), `needs_review=true`, and
  `ocr = {processing_status, old_pages, new_pages, old_low_quality_pages, new_low_quality_pages, review_required}`.
All OCR keys are omitted from digital-only responses.

## Run
```
/home/truien/venvs/contractdiff-ocr/bin/python -m pytest -q -p no:cacheprovider tests/test_ocr_api.py
```
Tests generate scans with PIL; OCR tests skip when `tesseract` is missing.

## Known gaps
- 30 s worker budget: realistic full-page 300-DPI scans fit only a few pages per request; the rest is `OCR_INCOMPLETE`.
- Pages with substantial digital text plus a scanned image region are not OCR'd (kept digital).
- `source_type` stays `PDF_DIGITAL` (schema literal); OCR origin is exposed via the additive fields.
