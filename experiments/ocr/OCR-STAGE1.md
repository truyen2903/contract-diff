# Adaptive OCR — Stage 1 (v5, Zero-Certification & Stateless Fail-Closed) Report

## 1. Change of Approach Implemented (Post-Review of `9f8e782`, Directives A–E & Findings 1–8)

- **A. No Certification for OCR Critical/Confusable/Table Tokens (`models.py`, `verify.py`, `critical.py`, `engine.py`)**:
  - Deleted OCR certification (`_schema_safe_verified` returning `True`, `_is_truly_lossless_reading`, `_inspect_raw_word_crop_quality`, and cross-job `claimed_positions` ownership ledger).
  - For `source == "OCR"`, critical tokens (`money`, `number`, `date`, `percent`, `negation`), confusable forms (`O` for `0` including `O,`, letters inside digit tokens, and **all** diacritic variants of Vietnamese negations such as `Câm` for `Cấm` with zero neighbor-list gating), and table cells are **never `verified=True`**.
  - Multi-pass re-OCR readings are preserved (`pad_src_px >= 2`, never clipping cell interiors inward), recording agreement status in located warnings (`OCR_UNVERIFIED line=L word=W ocr_needs_review readings_agree` / `readings_disagree(...)`), and every `OCR` page carries `"OCR_CONTENT_UNVERIFIED"`.
- **B. Zero Cross-Document State (`pipeline.py`, `render.py`)**:
  - Deleted `_DOC_PATHS` and worker `cached_path` / `cached_doc` caching. `process_pdf` reads one immutable `pdf_bytes` snapshot from the validated file descriptor and streams bytes per render request to the stateless worker, so atomic file replacement (`os.replace`) can never return stale content or mismatch preflight caps.
- **C. Digital Visibility Without Clip/Paint-Order Modeling (`detect.py`, `pipeline.py`)**:
  - Deleted `_VisibilityPageInterpreter` alpha modeling and `extract_unrotated_digital_content`.
  - Any page containing clip operators (`W`/`W*`), `/ExtGState` alpha/SMask (`ca < 1`, `CA < 1`, `/SMask`), degenerate text scale (`0 Tf`/`0 Tz`), invisible render modes (`3`/`7 Tr`), or overpaint candidates (filled rects/curves/shadings/images overlapping digital text) keeps in-CropBox digital text and emits `PDF_TEXT_VISIBILITY_UNCONFIRMED` + located `OCR_UNVERIFIED bbox=[...]` warnings (plus a 144-DPI OCR disagreement check when Tesseract and budget are available).
- **D. Complete Image & Cell Coverage Without Darkness or Single-Word Shortcuts (`detect.py`, `engine.py`, `verify.py`, `preprocess.py`)**:
  - Replaced preview darkness thresholds with exact pixel non-uniformity (`|px - bg| >= 2`) + sparse faint linear contrast stretch (catching `$76,432` drawn at gray level `238` on `255` white).
  - Removed `"any intersecting word"` region shortcuts: image regions and ruled table cells check residual unmasked pixels after masking all emitted words, rescuing uncovered sub-regions and emitting `OCR_UNVERIFIED bbox=[...]` for any remaining uncovered ink; unassigned crop symbols (`$`, `-`, `USD`) are never suppressed by partial word overlap.
- **E. Pixel Caps, Render Deadlines/EOF Degradation & Mixed 180° Line Order (`render.py`, `preprocess.py`, `engine.py`, `verify.py`)**:
  - `count_pdfminer_page_image_pixels` sums XObject images, `/SMask`, `/Mask`, `/Alternates`, Form/Pattern images, **and** inline `BI...ID...EI` images (`4x4 + 4x4 + 4x4 = 48` pixels).
  - `compute_capped_crop_geometry` enforces `(nh + 2 * pad) * (nw + 2 * pad) <= max_crop_pixels` **after** border padding across all verification and rescue crops.
  - Render deadlines cover lock acquisition, worker startup, non-blocking pipe writes, document/page load, and reads; worker EOF/failures degrade to `OCR_RENDER_FAILED_DEGRADED` + located `OCR_UNVERIFIED bbox=[...]`; expired verification deadlines never run a `50 ms` language probe.
  - Mixed-page assembly sorts `orient=180` OCR rows by `height_pt - bbox[3]` (preserving `first` then `second`) and emits `MIXED_PAGE_ROTATED_OCR_ORDER_UNCONFIRMED`.

## 2. Code Reduction & Own-Set Benchmark (`experiments/ocr/probe.py`)

- **Lines removed in `app/extractors/ocr/*.py`**: `6,774` -> `5,375` lines (**`1,399` net lines removed**: `2,695` deletions, `1,296` insertions).
- **Critical OCR token flag rate**: **100.0%** overall and **100.0%** on clean 300-DPI scans (`0` silent critical errors, `0` schema issues, `0` overlap violations).
- **Own-set accuracy (10 synthetic regimes + repo fixture)**: Mean CER **0.99%** / WER **4.43%**; category exact match: number **100.0%**, non-dong money **100.0%**, `VNĐ` **33.3%**, `₫` **0.0%** (raw `đ` kept & flagged), date **100.0%**, percent **100.0%**, negation **100.0%**, table cells **100.0%**.
