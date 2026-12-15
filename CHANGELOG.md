# Changelog

## Unreleased

- Automatically recognize scanned pages offline in PDF and hybrid uploads
  using Tesseract 5 with Vietnamese. Flag failed pages and preserve text layers.
- Inspect source crops, confirm or correct OCR lines and compare again.
  Keep pending edits across **Bản gốc** and **Song song**.
- Protect signed amounts, currency, dates, percentages and negation when
  classifying OCR differences. Recheck critical tokens against the image.
- Limit raster size, memory, cache size and lifetime of OCR processes.
  Add Linux and Windows OCR smoke jobs. See [OCR limits](docs/OCR-RESOURCES.md).

## v1.0.0-rc.1

This untagged release candidate is pending independent release approval.
OCR measurements were taken on `6223526`. The Experimental OCR UI label was added afterward on
`aedd/ocr-label`. Since `6223526`, `app/` is unchanged and changes under
`frontend/src/` are limited to the label and its tests. The release verifier
records the commit hash of the label branch tip. See the
[Candidate status](experiments/FINAL-CANDIDATE-STATUS.md).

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
  available. The UI and HTML report mark OCR as **OCR thử nghiệm (Experimental)**
  and warn that it can miss or misread text, numbers and negations or report
  false changes. Compare against the original pages.
  [Candidate status](experiments/FINAL-CANDIDATE-STATUS.md)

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
