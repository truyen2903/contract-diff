# ContractDiff demo guide

These seven walkthroughs use the repository's synthetic PDF fixtures. Start
with the first two scenarios, then show structure, table cells, original-page
evidence and a partial result on the longest pair in the allowed set.

## Start locally on Linux (Bash)

Use Python 3.14 and Node.js 24.15.0 or later in the 24.x line. From the
repository root, start the backend in one terminal.

```bash
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

From the repository root in a second terminal, start the frontend.

```bash
npm --prefix frontend ci
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [ContractDiff](http://127.0.0.1:5173) (`--strictPort` ensures Vite fails
instead of picking another port if 5173 is busy; if you omit `--strictPort`,
open the URL printed by Vite). Leave `VITE_API_BASE_URL` empty
so Vite proxies relative `/api` requests to the local backend. See the
[README installation instructions](../README.md#install-and-run-locally).

For each scenario, start with **Tạo lần so sánh mới** → **PDF kỹ thuật số** →
**Phiên bản cũ** and **Phiên bản mới** → **Phân tích phiên bản**. Load the files
in the order listed below. Select the named result in the clause tree.
**{N} cảnh báo** opens the warnings menu when present (including document and
page warnings even when there are no clause items). To filter flagged clause
items, use **Cần xem lại** (with its count) in the summary strip—an interactive
filter when clause items exist—or **Cần xem ({N})** in the clause tree when the
review count is positive; in **Toàn văn**, the filter narrows the clause tree
and selectable clauses while the document stream remains visible.

## 1. Money change in a service clause

- **Files.** [contract_old.pdf](../tests/fixtures/contract_old.pdf) and
  [contract_new.pdf](../tests/fixtures/contract_new.pdf).
- **Click path.** **Song song** → **Điều 2** (**Giá trị dịch vụ**) →
  **Chi tiết**.
- **Expected.** The panes show **12.000.000 đồng** and **15.000.000 đồng**.
  **Thay đổi số tiền** shows the two VND values, and **Nguồn trang 1** and
  **Ánh xạ ký tự nguồn chính xác** identify the source. **Nghiêm trọng**
  flags the amount change for review.
- **Observed.** HTTP 200, comparison and semantic stage `COMPLETE`. The
  selected row has `MONEY_CHANGE_MATERIAL` and `CRITICAL_PRIORITY_CHANGE`.
  Review the amount against page 1 of both originals.

## 2. Negation with an inline fallback

- **Files.** [contract_old.pdf](../tests/fixtures/contract_old.pdf) and
  [contract_new.pdf](../tests/fixtures/contract_new.pdf).
- **Click path.** **Gộp** → **Điều 4** (**Thời gian thực hiện**) →
  **Chuyển sang Song song**. The extracted **Điều 4** item includes the
  **Điều 5. Bảo mật và chuyển giao** text across the page boundary.
- **Expected.** **Gộp** reports missing or inconsistent position data for this
  item. In **Song song**, compare **được chuyển giao** with **không được
  chuyển giao** near the end of the panes. The review panel shows **Phủ định
  trong điều khoản thay đổi** and **Nguồn trang 1, 2**.
- **Observed.** HTTP 200, comparison and semantic stage `COMPLETE`, with
  `NEGATION_CHANGE` and row priority `CRITICAL`. The inline fallback is a
  view-level evidence limit. Read both panes and confirm the negation in the
  originals.

## 3. One article added and one deleted

- **Files.** [Pair 12 old.pdf](../experiments/blitz/pairs/12-doi-soat/old.pdf)
  and [new.pdf](../experiments/blitz/pairs/12-doi-soat/new.pdf).
- **Click path.** **Toàn văn** (default) → select **Điều 2** (**Hạn mức bảo
  lãnh nhập khẩu**) → select **Điều 2** (**Lịch kiểm tra nước mặt**).
- **Expected.** The guarantee article has a red struck-through block with a
  **-** gutter mark in **Toàn văn** and a **−** (tooltip/accessible label:
  **Đã xóa**) marker in the clause tree. The water inspection article has a
  green block with a **+** gutter mark in **Toàn văn** and a **+**
  (tooltip/accessible label: **Đã thêm**) marker in the clause tree. Use the
  titles to distinguish the two rows with the same article number.
- **Observed.** HTTP 200, comparison and semantic stage `COMPLETE`, with one
  `DELETED` and one `ADDED` article. Both rows flag `ARTICLE_ADD_DELETE`
  (**Thêm hoặc xóa toàn bộ điều khoản**) for review.

## 4. One changed cell in a table spanning two pages

- **Files.** [Pair 56 old.pdf](../experiments/blitz/pairs/56-bang-khong-vien-ngat-trang/old.pdf)
  and [new.pdf](../experiments/blitz/pairs/56-bang-khong-vien-ngat-trang/new.pdf).
- **Click path.** **Song song** → **Điều 1** (**Biểu giá vật tư bảo trì hệ
  thống thông gió**). Read the table summary and find **Đồng hồ đo áp suất
  vi sai** in the grid.
- **Expected.** The **Khối lượng** cell shows old **6** and new **9**. The
  summary begins **1 ô đổi**, and the table displays **Số liệu thay đổi
  chưa được giải thích**.
- **Observed.** HTTP 200, comparison, semantic stage and table `COMPLETE`,
  with `UNEXPLAINED_NUMBER_CHANGE`. The warning calls for verifying the
  quantity in both original tables.

## 5. An article moves and receives a new number

- **Files.** [Pair 11 old.pdf](../experiments/blitz/pairs/11-du-tru-kho/old.pdf)
  and [new.pdf](../experiments/blitz/pairs/11-du-tru-kho/new.pdf).
- **Click path.** **Song song** → **Điều 1 → Điều 2** (**Định mức dự trữ**).
  Select the row with the **↪** (tooltip/accessible label: **Đã chuyển**)
  marker in the clause tree.
- **Expected.** The text about **kho phía Đông** appears on **Trang 1** in
  **Bản cũ** and **Trang 2** in **Bản mới**. Look for **Di chuyển nguyên văn
  điều khoản** and **Thứ tự các điều khoản có hiệu lực đã thay đổi**.
- **Observed.** HTTP 200, comparison and semantic stage `COMPLETE`, with a
  `MOVED` row and `STRUCTURAL_OPERATIVE_ORDER_CHANGED`. The order change
  warrants review even though this article's body moved verbatim.

## 6. Overlay on the original PDF page

- **Files.** [contract_old.pdf](../tests/fixtures/contract_old.pdf) and
  [contract_new.pdf](../tests/fixtures/contract_new.pdf).
- **Click path.** **Overlay** → **Điều 2** (**Giá trị dịch vụ**) →
  **Bản cũ** → **Bản mới**.
- **Expected.** Page **1 / 2** shows a selected **~** region over the service
  value clause in both versions (tooltip/accessible label: **Sửa nội dung ·
  Giá trị dịch vụ**). The region marks the clause location on the original page.
- **Observed.** HTTP 200, comparison and semantic stage `COMPLETE`. Overlay
  accepted both originals and rendered the selected region on both versions.
  The money review warning from scenario 1 still applies. Overlay availability
  depends on page matching, geometry and evidence boxes.

## 7. Longer digital pair with partial analysis

- **Files.** [Pair 48 old.pdf](../experiments/blitz/pairs/48-tu-van-nhieu-bang/old.pdf)
  (six pages) and [new.pdf](../experiments/blitz/pairs/48-tu-van-nhieu-bang/new.pdf)
  (five pages).
- **Click path.** **Song song** → **Khoản 4.2** under **Điều 4** (**Tiến độ
  thực hiện**) → **{N} cảnh báo**.
- **Expected.** The old pane shows the clause on **Trang 3**. The new pane
  shows **Không có nút tương ứng**. The summary says **Phân tích tín hiệu
  chưa hoàn tất**, and the row shows **Chưa đánh giá**. The warnings also
  include **Căn chỉnh điều khoản cần kiểm tra**.
- **Observed.** HTTP 200, comparison `PARTIAL`, semantic stage
  `INCOMPLETE_BUDGET`, limitation `SEMANTIC_ANALYSIS_INCOMPLETE`, and row
  priority `UNASSESSED`. The API also returned irregular table refusals in
  this pair. Use the available text differences to guide manual review.

## COMPLETE vs PARTIAL vs INCOMPLETE

| Status | Meaning |
| --- | --- |
| `routing_metadata.processing_status = COMPLETE` | The structured comparison finished without a routing limitation and the semantic stage completed. Review warnings, individual table refusals and incomplete OCR can still be present. |
| `routing_metadata.processing_status = PARTIAL` | The API returned a result with a routing limitation or incomplete semantic analysis. Read the warnings. If the semantic stage is `INCOMPLETE_BUDGET`, changed items can show **Chưa đánh giá** (`UNASSESSED`). Other limitations can affect alignment or diff coverage. |
| `ocr.processing_status = INCOMPLETE` | **EXPERIMENTAL** OCR left eligible pages unfinished, for example when the OCR budget was exhausted. This can accompany an HTTP 200 comparison marked `COMPLETE`. Under **{N} cảnh báo**, look for **Nhận dạng OCR thử nghiệm (Experimental) chưa hoàn tất do giới hạn thời gian xử lý** and review the flagged originals. OCR can also report `FAILED`. |

The summary **Có nội dung cần xem lại** can appear on a `COMPLETE` result.
The UI and HTML report label OCR as **OCR thử nghiệm (Experimental)**. OCR
may miss or misread text, numbers and negations and may report false changes.
Compare against the original pages.
All PDF comparisons display **Chỉ so sánh văn bản; hình ảnh, bố cục và nội
dung đồ họa cần xem lại trên bản gốc.** Hard limits can return an error instead
of a comparison. See the [product limits](PRODUCT-LIMITS.md).

## What not to demo

- **EXPERIMENTAL OCR as a scan comparison.** The permitted fixture PDFs
  contain selectable text and no embedded images, so none exercises Option A.
  The existing measurements on `6223526` report no OCR text from the tested
  dense Vietnamese scans within the API budget, and any page where the
  extractor returns non-empty text after NUL removal and whitespace trimming
  (such as a scan with a text-yielding stale hidden text layer) bypasses OCR
  (`DIGITAL_IMAGE_PAGES` also requires a detected image and flags image
  presence without checking image contents). Wherever a comparison
  depends on scanned or image-based content, inspect the original documents
  directly rather than relying on flagged pages and values alone.
- **Re-scans as proof of a real edit.** In the existing re-scan measurements on
  `6223526`, identical underlying content produced false `MODIFIED` results when
  both scans returned OCR text.
- **Third-party documents.** Use only the synthetic files linked above.

See the [EXPERIMENTAL OCR measurements and practical advice](PRODUCT-LIMITS.md#experimental-ocr-measurements-and-practical-advice).

## Verification record

OCR measurements were taken on `6223526`. The Experimental OCR UI label was
added afterward on `aedd/ocr-label`. Since `6223526`, `app/` is unchanged and
changes under `frontend/src/` are limited to the label and its tests. The
release verifier records the commit hash of the label branch tip.

Walkthroughs 1–7 were verified against `42e56dc` using the real FastAPI
multipart route and normal comparison workers through an in-process ASGI
transport. The React walkthroughs used those API responses in a
DOM harness. The Overlay check also ran the real pdf.js renderer against both
original files with a local canvas, and the offline Vite build passed. That
walkthrough session's sandbox prevented Uvicorn from binding port 8071 and
Playwright from starting Chromium, so dedicated live-browser screenshots for
all seven demo walkthroughs were not taken in that session; separate browser
Final Acceptance on `42e56dc` is **APPROVED**. Suite and install results are
tracked by revision in
[Verification on final commit](../experiments/FINAL-CANDIDATE-STATUS.md#verification-on-final-commit).
