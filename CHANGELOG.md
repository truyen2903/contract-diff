# Changelog

## v1.0.0-rc.1

Release candidate ahead of a stable release. This entry is untagged and
independent release approval is pending; see
[Candidate status](experiments/FINAL-CANDIDATE-STATUS.md) and pending
[Verification on final commit](experiments/FINAL-CANDIDATE-STATUS.md#verification-on-final-commit).

### Features

- Compare pasted Vietnamese contract text or digital text-layer PDFs. See
  added, deleted, modified and moved clauses and cell-level edits in alignable
  tables. [README](README.md#try-a-comparison)
- Review flagged changes in amounts, dates, deadlines, percentages, obligations
  and references. Inspect stream-level **Trang** dividers in **Toàn văn**, or
  switch to **Song song** / **Gộp** for an aligned clause's source pages
  (**Trang** / **Nguồn trang**) and check mapping precision and change, entity
  and relation details in **Chi tiết**. [README](README.md#contractdiff)
- Switch among **Toàn văn**, **Song song**, **Gộp** and PDF **Overlay**. Export a
  standalone HTML report with **Xuất báo cáo** (after confirming the download
  prompt). [README](README.md#try-a-comparison)
- **EXPERIMENTAL** local OCR (Option A) runs automatically on eligible
  image-only scan pages when system Tesseract and the Python OCR imports are
  available, flagging OCR evidence for manual review.
  [README](README.md#experimental-ocr-option-a)

### Known limits

- Upload accepts PDFs and can reject invalid, encrypted, oversized or overly
  complex input. PDF comparison covers extracted text. Images, graphics and
  layout require review in the original files.
- Alignment, table and semantic analysis can hit processing limits. Partial
  results can leave review risk unassessed. Irregular table grids and ambiguous
  column matches require manual checking.
- **Overlay** requires both original PDFs and compatible page geometry and
  matching evidence. HTML export has a size cap and shows a truncation notice
  when entries are omitted. Exported reports contain contract text.
- **EXPERIMENTAL** OCR can time out and return no text on dense Vietnamese scans,
  re-scanning the same page can produce false modifications, and any page where
  the extractor returns non-empty text after NUL removal and whitespace trimming
  (such as a scan with a text-yielding hidden text layer) bypasses OCR
  (`DIGITAL_IMAGE_PAGES` also requires a detected image). Inspect the original
  documents directly wherever a comparison depends on scanned content.

See the [product limits](docs/PRODUCT-LIMITS.md) for scope, failure modes and
source links. [README](README.md#product-limits)
