# ContractDiff product limits

These are the default limits for the `aedd/final-candidate` release candidate.
OCR measurements were taken on `6223526`. The Experimental OCR UI label was
added afterward on `aedd/ocr-label`. Since `6223526`, `app/` is unchanged and
changes under `frontend/src/` are limited to the label and its tests. The
release verifier records the commit hash of the label branch tip. See
[FINAL-CANDIDATE-STATUS.md](../experiments/FINAL-CANDIDATE-STATUS.md). The app
uses the structured comparison routes. Plain text and digital text-layer PDFs
are the supported paths (the upload tab is labeled **PDF kỹ thuật số**); local
OCR (Option A) for eligible image-only scanned pages is **EXPERIMENTAL** and
triggers automatically when Tesseract and Python OCR imports are available. The
large-document and **EXPERIMENTAL** OCR measurements come from specific small
samples, so page counts alone do not predict the result.

| Limit or behavior | What to expect | Source |
| --- | --- | --- |
| PDF upload | Accepts `.pdf` files only, up to 15 MiB and 100 pages per file (DOCX and other non-PDF formats are refused). The request body cap is 31 MiB. Invalid or encrypted PDFs can be refused. Sided upload errors can identify the old or new file. | [Configuration](../app/core/config.py), [upload validation](../app/services/document_service.py), [upload form](../frontend/src/components/ComparisonForm.tsx), [additive API](API-ADDITIVE.md) |
| Text and PDF extraction | Up to 500,000 characters per version, 200,000 decoded Unicode characters per PDF page, and 16 consecutive combining marks. Complex PDFs can hit separate decoding or extraction limits below the size and page caps. | [Configuration](../app/core/config.py), [PDF extractor](../app/extractors/pdf_extractor.py), [large-document report](../experiments/limits/REPORT.md) |
| Worker | One 30-second processing budget for the job. Linux uses a 768 MiB RSS watchdog and a 1.5 GiB address-space limit. Windows uses a 768 MiB Job Object commit limit. Two worker slots per API process. When both are occupied, the API returns `SERVER_BUSY`. | [Configuration](../app/core/config.py), [worker](../app/core/worker.py) |
| Structured result | Up to 3,000 structure nodes per version and 8 MiB for the compact result. Alignment defaults include 50,000 candidate pairs and 5 million score-work units, with a 2 million index-posting cap. Hard resource limits can return errors such as `ALIGNMENT_BUDGET_EXCEEDED` or `RESULT_TOO_LARGE`. Optional PDF geometry can be dropped to fit. | [Configuration](../app/core/config.py), [worker job](../app/core/jobs.py), [large-document report](../experiments/limits/REPORT.md) |
| Clause matching | Exact matches and pairs that meet the shortcut checks can bypass full alignment. Full alignment can detect paragraph moves across line wrapping and recover split, merged or differently labeled structural relationships. Relationship recovery has a default budget of 500,000 work units. Non-verbatim restructuring preserves the review signals on its member rows. | [Routing](../app/engines/diff_router.py), [alignment](../app/engines/compact_alignment.py), [relationship recovery](../app/engines/relationship_recovery.py), [configuration](../app/core/config.py) |
| Long documents | Qualifying digital PDF pairs can receive larger budgets based on the amount and variety of their content. A returned result is `PARTIAL` when the semantic stage is incomplete or routing reports limitations, and `COMPLETE` otherwise. A semantic budget failure adds `SEMANTIC_ANALYSIS_INCOMPLETE` and marks risk `UNASSESSED`. **EXPERIMENTAL** OCR status (`COMPLETE`, `INCOMPLETE` or `FAILED`) and other review warnings can accompany a `COMPLETE` comparison result. | [Budget tiers](../app/engines/budget_tier.py), [structured result](../app/engines/compact_alignment.py), [large-document report](../experiments/limits/REPORT.md) |
| Table and text matching | Pipe-delimited, tab-delimited and PDF geometry tables can yield cell-level changes. Parser and diff defaults are 4,000 cells per document and 4,000 cells per comparison, with a 2,048-entity table diff default. Irregular grids can return `REFUSED_IRREGULAR`, and budget limits can return `INCOMPLETE_BUDGET`. For header-only column matches without enough body evidence, look for `COLUMN_ALIGNMENT_AMBIGUOUS`. A capped text diff can warn `DIFF_SEGMENT_APPROXIMATED`. | [Configuration](../app/core/config.py), [table diff](../app/engines/table_diff.py), [text diff](../app/engines/text_diff.py), [additive API](API-ADDITIVE.md) |
| PDF scope and image pages | Every structured PDF result includes the text-only notice (**Chỉ so sánh văn bản; hình ảnh, bố cục và nội dung đồ họa cần xem lại trên bản gốc.**). Pages with a detected image where the extractor returns non-empty text after NUL removal and whitespace trimming (including scans with a text-yielding hidden or stale text layer) are listed per side in `DIGITAL_IMAGE_PAGES` (shown under **{N} cảnh báo** when present as **Trang có hình ảnh: hãy xem lại trên bản gốc (...)**); this warning reports image presence without inspecting image contents. Eligible scan pages enter the **EXPERIMENTAL** OCR path and are listed in the `ocr` summary, including skipped or failed ones. Changes to images, layout and graphics on digital pages are outside scope. | [Structured result](../app/engines/compact_alignment.py), [OCR bridge](../app/extractors/ocr_bridge.py), [result summary](../frontend/src/components/ResultSummary.tsx) |
| EXPERIMENTAL OCR eligibility and automatic trigger | Plain text and digital text-layer PDFs are the supported paths. **EXPERIMENTAL** Option A has no separate UI/API opt-in toggle: it triggers automatically when system Tesseract and the Python OCR imports are available, the extractor reports an image, and extracted text is empty after NUL removal and whitespace trimming. Any page where the extractor returns non-empty text after NUL removal and whitespace trimming (including a scan with a text-yielding stale hidden OCR layer) bypasses OCR and stays on the digital path; `DIGITAL_IMAGE_PAGES` lists it only when an image is also detected, without checking image contents. The UI labels OCR notices, affected pages and evidence **OCR thử nghiệm (Experimental)**. The summary and HTML report warn that OCR may miss or misread text, numbers and negations and may report false changes. Compare against the original pages. Always open **{N} cảnh báo** for document and page OCR warnings even when no clauses exist; **Cần xem lại** (shown with its count in the summary strip, and non-interactive when there are no clause items) and **Cần xem ({N})** (shown in the clause tree only for a positive review count) are clause-level review filters that in **Toàn văn** narrow the tree and selectable clauses while keeping the document stream visible. | [OCR bridge](../app/extractors/ocr_bridge.py), [worker job](../app/core/jobs.py), [warning labels](../frontend/src/semanticStage.ts), [result summary](../frontend/src/components/ResultSummary.tsx), [clause tree](../frontend/src/components/StructuralTree.tsx) |
| EXPERIMENTAL OCR budget and fallback | Eligible scan pages are capped at 20 across the pair; 21 or more returns HTTP 422 `OCR_PAGE_LIMIT_EXCEEDED` (**Tài liệu có quá nhiều trang scan cần OCR thử nghiệm (Experimental) (tối đa 20 trang mỗi lần so sánh). Có thể bỏ sót hoặc đọc sai chữ, số và từ phủ định, hoặc báo thay đổi không có thật. Hãy đối chiếu với các trang gốc.**). **EXPERIMENTAL** OCR has up to 20 seconds within the 30-second worker budget and reserves 5 seconds before the job deadline. Static cost-model skips and runtime timeouts behave differently: a page skipped up front by the static page-size cost model receives `OCR_INCOMPLETE` (**Nhận dạng OCR thử nghiệm (Experimental) chưa hoàn tất do giới hạn thời gian xử lý**) with no OCR text while successful planned pages in the same request can still be committed (if no pages fit the static plan, all eligible pages receive `OCR_INCOMPLETE`); by contrast, a runtime timeout or deadline expiry discards the entire staged OCR batch across both sides and marks all eligible scanned pages `OCR_INCOMPLETE`. An unavailable engine or missing Python OCR import warns `OCR_FAILED` and `OCR_ENGINE_UNAVAILABLE`. Tesseract can fall back to available languages if a requested pack is missing. | [Configuration](../app/core/config.py), [OCR bridge](../app/extractors/ocr_bridge.py), [Tesseract wrapper](../app/extractors/ocr/tesseract.py) |
| EXPERIMENTAL OCR uncertified evidence | Critical OCR values—numbers, currency amounts, dates, percentages, negations, confusable characters and table cells—are **never certified**, even when multi-pass OCR readings agree. Every OCR page carries `OCR_CONTENT_UNVERIFIED` (**Nội dung OCR thử nghiệm (Experimental) chưa xác thực, cần đối chiếu với bản gốc**) and critical tokens add `OCR_CRITICAL_TOKEN_UNVERIFIED` (**Số tiền, ngày tháng hoặc con số quan trọng từ OCR thử nghiệm (Experimental) cần đối chiếu bản gốc**) with page and position evidence when available. | [OCR bridge](../app/extractors/ocr_bridge.py) |
| EXPERIMENTAL OCR measured behavior | On measured code revision `6223526` (byte-identical app code to `aedd/final-candidate`; see [FINAL-CANDIDATE-STATUS.md](../experiments/FINAL-CANDIDATE-STATUS.md); 48 pages from 2 PDFs, simulated re-scans, small sample), dense Vietnamese scan pages returned no API text within 20 s in 24/24 pairs (`INCOMPLETE` with review warnings), physical historical pages returned text in 13/24 pairs, and 13/13 pairs with text on both sides reported a false `MODIFIED`. Median paired request time was ~10.8 s (10.84 s) and peak API tree RSS was ~496 MiB (495.7 MiB). The OCR review report is in the private project history. See below for full numbers and practical advice. | [OCR bridge](../app/extractors/ocr_bridge.py), [candidate status](../experiments/FINAL-CANDIDATE-STATUS.md) |
| Overlay | Requires two original `.pdf` files. It refuses DOCX, page-count or frame mismatches, missing or invalid change boxes, and insufficient page-matching evidence. Matching normally requires a unique unchanged anchor on each page. A single-page pair can qualify through an aligned item with matching box origins. A CropBox can cause refusal when the visible pdf.js frame differs from the extraction frame. | [Overlay plan](../frontend/src/overlay.ts), [pdf.js renderer](../frontend/src/components/OverlayView.tsx) |
| Local processing and HTML export | The default setup sends inputs to the local comparison API. **Overlay** reads original files in the browser and uses bundled pdf.js assets. **Xuất báo cáo** asks for confirmation in a browser prompt (**Báo cáo HTML chứa nội dung kết quả so sánh. Bạn có muốn tải xuống không?**) before downloading a local HTML file with contract text and no network calls when opened. The 4 MiB export limit can omit entries and displays a truncation notice. | [API client](../frontend/src/api.ts), [Vite proxy](../frontend/vite.config.ts), [pdf.js renderer](../frontend/src/components/OverlayView.tsx), [HTML export](../frontend/src/report.ts) |

## EXPERIMENTAL OCR measurements and practical advice

Measured on code revision `6223526`, before the Experimental OCR UI label was
added, with Tesseract 5.5.0 (`vie+eng`) and Python 3.14.4 across **48 unique
source pages from 2 digit-heavy PDFs** (24 dense Vietnamese pages with a digital text-layer
reference and 24 physical historical pages with a noisy hidden-OCR reference),
comparing a clean scan against a **simulated re-scan** (48 endpoint pairs, 96
uploaded pages). **This is a small sample from two documents with simulated
re-scans, not a population estimate.**

- **Dense Vietnamese scanned pages**: returned **no OCR text** through the API
  within the **20 s** OCR budget in **24/24 pairs** (`0/48` uploaded pages) and
  reported `INCOMPLETE` (`OCR_INCOMPLETE`) with review warnings. In a separate
  dense Vietnamese sweep (1, 2, 3, 4 and 6 pages per side, 3 rotations each, 15
  requests), no tested size completed OCR, including 1 page per side
  (`10.97–11.18 s`, 0 OCR lines, review required in all 15 requests).
- **Physical historical pages**: returned OCR text on both sides in **13/24
  pairs** (`3/12` baseline, `10/12` fresh; the remaining `11/24` were
  `INCOMPLETE`, and all `24/24` required review).
- **False `MODIFIED` on re-scans**: whenever OCR text existed on both sides of
  a re-scanned page, a false `MODIFIED` clause was reported in **13/13 pairs**
  (`13/48` total pairs, on unchanged underlying content).
- **Digit accuracy and uncertified critical values**: through the API across
  both renderings, exact digit-token matches were **0/2630 (0.0%)** on dense
  Vietnamese pages (counting empty timeout output as missing) and **497/1578
  (31.5%)** on physical historical pages against the noisy reference
  (`14.2%–14.6%` baseline, `61.1%–61.5%` fresh). Without the API pair timeout,
  standalone CLI OCR matched `69.4%–82.0%` (`2000/2630`, `76.0%`) of Vietnamese
  digit tokens and `64.1%–75.0%` (`1090/1578`, `69.1%`) of physical digit
  tokens. Critical values are **never certified**; any-review coverage on
  critical tokens was `100.0%` (`0` silent errors).
- **Single-edit tamper cases**: across **6** single-edit tamper cases (3
  physical, 3 Vietnamese), only **1/6** was detected at the target clause; the
  other **5/6** were `INCOMPLETE` and received **page-level review**; **0/6**
  were silently passed.
- **20-page cap, latency and memory**: a **20-page** (`10+10`) mixed-source
  request returned HTTP 200 with `INCOMPLETE` and text on `0/20` pages
  (`11.84 s`, `441.5 MiB` peak RSS); a **21-page** (`10+11`) request returned
  **HTTP 422 `OCR_PAGE_LIMIT_EXCEEDED`** (`0.42 s`). Across the 48 paired API
  requests, median latency was **~10.8 s** (`10.84 s`, range `10.58–20.75 s`;
  mean `6.65 s` per uploaded page) and peak sampled API process-tree RSS was
  **~496 MiB** (`495.7 MiB`).
- **Practical advice**: Plain text and digital text-layer PDFs (where contract
  terms are digital text rather than embedded images) are the supported input
  paths; even on digital PDFs, changes inside images, graphics, and layout are
  outside scope. Use scanned PDFs only as a flagged review aid, never as an
  automated check. Because any page where the extractor returns non-empty text
  after NUL removal and whitespace trimming (such as a scan with a text-yielding
  stale hidden text layer) bypasses OCR, and `DIGITAL_IMAGE_PAGES` requires a
  detected image and does not inspect image contents, reviewing flagged pages
  and values alone cannot establish that a scanned comparison caught all
  changes: inspect the original documents directly wherever a comparison depends
  on scanned or image-based content.

Earlier OCR API notes in the private project history describe a broader
scan heuristic. The current **EXPERIMENTAL** OCR bridge defines Option A
eligibility.
