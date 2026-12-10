# ContractDiff

ContractDiff compares two versions of a Vietnamese contract from pasted plain
text or two uploaded `.pdf` files. Plain text and digital text-layer PDFs are
the supported paths (the upload tab is labeled **PDF kỹ thuật số**). Local OCR
(Option A) is **EXPERIMENTAL** and triggers automatically when system Tesseract
and the Python OCR imports are available on uploaded PDF pages with a detected
image where the extractor returns no non-empty text after NUL removal and
whitespace trimming; any page where the extractor returns non-empty text after
NUL removal and whitespace trimming (for example, a scan with a text-yielding
hidden or stale text layer) bypasses OCR and remains on the digital path
(listed in `DIGITAL_IMAGE_PAGES` only when an image is also detected).

The result shows added, deleted, modified and moved clauses, with cell-level
changes for tables it can align. It flags changes that need review, such as
changes to amounts, dates, deadlines, percentages, obligations and
cross-references. The default **Toàn văn** view shows the full-document diff
with stream-level **Trang** dividers and multi-page clause span notes; switch
to **Song song** or **Gộp** and select an aligned clause with source evidence
to see its per-clause source pages (for example **Trang** and **Nguồn trang**,
or **Nguồn trang chưa có** when page evidence is unavailable) and open
**Chi tiết** to check whether the source text mapping is exact, approximate,
or unavailable when zero referenced nodes resolve (**Chưa có nút nguồn**).
Unaligned-only items cannot open the per-clause analysis panel in those
views. **Overlay** can show positions on the PDF page where the evidence
supports it. Risk priorities are technical signals for human review.

This is a release candidate on branch `aedd/final-candidate`; its application
code (`app/`, `frontend/`, `tests/`, `requirements.txt`) is byte-identical to
measured code revision `6223526`. See the
[candidate status record](experiments/FINAL-CANDIDATE-STATUS.md) for commit
provenance (reviewed diff based on `95aabb5`, final documentation commit
pending), the `6223526` measurements, browser Final Acceptance on `42e56dc`,
and pending
[Verification on final commit](experiments/FINAL-CANDIDATE-STATUS.md#verification-on-final-commit)
(recorded by the release verifier after the final documentation commit). The
local Git refs show it has yet to merge into `main`. Independent approval of
the release candidate as a whole has yet to be obtained.

## Install and run locally

Use Python 3.14 and Node.js 24.15.0 or later in the 24.x line. CI selects
Python 3.14 and Node 24, and the frontend lockfile sets the minimum for
Node 24. Python dependencies are pinned in `requirements.txt`, and
`npm ci` installs from `frontend/package-lock.json`. Installation needs
access to the package registries or a populated local cache.

### Linux (Bash)

From the repository root, start the backend in one terminal.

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

### Windows (PowerShell)

From the repository root, start the backend in one terminal.

```powershell
py -3.14 -m venv .venv
& .venv/Scripts/python.exe -m pip install -r requirements.txt
& .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

If the `py` launcher is unavailable, use `python -m venv .venv` after
confirming that `python --version` reports Python 3.14.

From the repository root in a second terminal, start the frontend.

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [the local app](http://127.0.0.1:5173) (`--strictPort` ensures Vite fails
instead of picking another port if 5173 is busy; if you omit `--strictPort`,
open the URL printed by Vite). Leave `VITE_API_BASE_URL` empty
for relative `/api` requests. Vite proxies those requests in dev and preview
to `http://127.0.0.1:8000` by default. If FastAPI uses port 8001, set
`CONTRACTDIFF_API_TARGET` in the frontend shell before starting Vite.

- In Bash, run `export CONTRACTDIFF_API_TARGET=http://127.0.0.1:8001`.
- In PowerShell, run `$env:CONTRACTDIFF_API_TARGET = 'http://127.0.0.1:8001'`.

`VITE_API_BASE_URL` is a browser-side URL prefix read by Vite at dev startup
or build time. An absolute URL sends contract inputs directly to that host.
The API has no CORS middleware. Use the same-origin proxy for the local setup.

### EXPERIMENTAL OCR (Option A)

Scanned-page OCR is **EXPERIMENTAL**; plain text and digital text-layer PDFs
are the supported paths and work without Tesseract. There is no separate UI or
API opt-in toggle: when system Tesseract and the Python OCR imports are
available, uploaded PDF pages with a detected image and no extracted text
after NUL removal and whitespace trimming enter the **EXPERIMENTAL** OCR path
automatically. Any page where the extractor returns non-empty text after NUL
removal and whitespace trimming (such as a scan with a text-yielding stale
hidden OCR layer) bypasses OCR and stays on the digital path;
`DIGITAL_IMAGE_PAGES` lists it only when an image is also detected, without
inspecting the image's contents.

Install Tesseract with Vietnamese (`vie`) and English (`eng`) language data.
Tesseract is a system dependency with no version pin in this repo. On Debian or
Ubuntu, the packages are `tesseract-ocr`, `tesseract-ocr-vie` and
`tesseract-ocr-eng`. On Windows, install Tesseract with both language packs and
put the folder containing `tesseract.exe` on `PATH`. In the backend terminal,
run `tesseract --version` and `tesseract --list-langs` and check for both `vie`
and `eng`.

The standard Python install includes `numpy==2.5.5` and
`opencv-python-headless==5.1.0.95` from `requirements.txt`, and `pypdfium2`
through `pdfplumber`. Check the **EXPERIMENTAL** OCR imports with the backend
Python executable:

```bash
.venv/bin/python -c "import numpy, cv2, pypdfium2"
```

```powershell
& .venv/Scripts/python.exe -c "import numpy, cv2, pypdfium2"
```

If the OCR stack cannot import or Tesseract is unavailable, eligible scan pages
yield no OCR text and emit `OCR_FAILED` and `OCR_ENGINE_UNAVAILABLE` review
warnings, while plain text and digital text-layer pages still compare normally.
If a language pack is missing, Tesseract can fall back to available languages;
verify both `vie` and `eng` before testing Vietnamese scans.

## Try a comparison

Use synthetic material for the demo. In **PDF kỹ thuật số** mode, load
`tests/fixtures/contract_old.pdf` under **Phiên bản cũ** and
`tests/fixtures/contract_new.pdf` under **Phiên bản mới**. Click
**Phân tích phiên bản**: **Toàn văn** opens by default and shows the
12.000.000 đồng -> 15.000.000 đồng change under stream-level **Trang**
dividers; switch to **Song song** or **Gộp** and select the changed clause to
check its source page (**Trang** and **Nguồn trang**), the extracted VND delta,
and **Chi tiết**.

For **Văn bản** mode, paste `ĐIỀU 1. Giá trị hợp đồng là 100.000.000 đồng.`
and `ĐIỀU 1. Giá trị hợp đồng là 120.000.000 đồng.` into the old and new
fields.

Views in toolbar order (left to right):

- **Song song** shows the selected aligned clause in old and new panes, with
  per-clause source-page labels (for example **Trang** and **Nguồn trang**;
  missing-side and fallback states include **—** on the absent side of an added
  or deleted clause and **Không có trang** / **Nguồn trang chưa có** when page
  evidence is unavailable) and **Chi tiết** (which can also report **Chưa có
  nút nguồn** when no referenced node is present); unaligned-only items cannot
  open the per-clause analysis panel here. Use it to read both versions or when
  an inline view reports missing evidence.
- **Gộp** shows old and new edits inline for the selected aligned clause, with
  per-clause source-page labels (for example **Trang** and **Nguồn trang**;
  missing-side and fallback states include **Cũ: —** or **Mới: —** when the
  two sides differ in page evidence, **—** when neither node is present, and
  **Không có trang** / **Nguồn trang chưa có** when page evidence is
  unavailable) and **Chi tiết** (which can also report **Chưa có nút nguồn**
  when no referenced node is present); unaligned-only items cannot open the
  per-clause analysis panel here. Use **Chuyển sang Song song** if the app
  reports missing or inconsistent spans.
- **Toàn văn** is the default. Read the full document as a git-style diff with
  stream-level **Trang** dividers and multi-page clause span notes (without the
  per-clause source-page badge or **Chi tiết**). Deleted text is red and struck
  through, additions are green, and moves are marked in yellow.
- **Overlay** highlights changed clause regions on original PDF pages
  rendered locally by pdf.js. Select a clause or switch files with **Bản cũ**
  and **Bản mới**. It refuses if page matching or evidence is insufficient.

**Cần xem lại** (displayed with its count in the summary strip) and
**Cần xem ({N})** (shown in the clause tree filter only when the review count
is positive) are clause-level review filters. When there are no clause items,
**Cần xem lại** is a non-interactive statistic rather than a button. In
**Toàn văn**, activating the review filter narrows the clause tree and which
clauses can be selected, while the document stream remains visible. Open
**{N} cảnh báo** (shown only when warnings exist) to inspect document and page
warnings—including OCR warnings—even when there are no clause items. Any
Vietnamese UI messages mentioning OCR (such as
**Đã nhận dạng OCR trên trang scan; văn bản cần đối chiếu với bản gốc**,
**Nội dung OCR chưa xác thực, cần đối chiếu với bản gốc**, or
**Nhận dạng OCR chưa hoàn tất do giới hạn thời gian xử lý**) come from the
**EXPERIMENTAL** OCR path even though the Vietnamese UI labels themselves do
not say "experimental".

**Xuất báo cáo** asks for confirmation in a browser prompt (**Báo cáo HTML
chứa nội dung kết quả so sánh. Bạn có muốn tải xuống không?**) before
downloading a standalone HTML file (capped at 4 MiB, with a truncation notice
if entries are omitted) that contains contract text. Keep it
local and handle it like the originals. It stays on disk until removed and
makes no network calls when opened. With the default setup, the app only calls
the local backend and serves browser assets locally.

## Product limits

- PDF upload accepts `.pdf` files only, up to 15 MiB and 100 pages per file
  (31 MiB request body cap; DOCX and other non-PDF formats are unsupported in
  both upload and **Overlay**). Text mode accepts up to 500,000 characters per
  version. Worker processing has one 30-second deadline, two worker slots per
  API process (`SERVER_BUSY` when full), a 768 MiB RSS watchdog with a 1.5 GiB
  address-space limit on Linux, and a 768 MiB per-process commit limit through
  a Windows Job Object.
- Long, varied digital text-layer PDFs may qualify for larger internal budgets.
  A returned comparison has status `COMPLETE` or `PARTIAL`. Partial results
  carry limitations or warnings, including `SEMANTIC_ANALYSIS_INCOMPLETE`
  (`UNASSESSED` risk) or incomplete tables. Hard resource caps can return an
  error instead of a result.
- Every PDF result carries a text-only scope notice (**Chỉ so sánh văn bản;
  hình ảnh, bố cục và nội dung đồ họa cần xem lại trên bản gốc.**). Open
  **{N} cảnh báo** (when present) for digital pages with detected images
  (`DIGITAL_IMAGE_PAGES`, shown as **Trang có hình ảnh: hãy xem lại trên bản
  gốc (...)**) and for **EXPERIMENTAL** OCR warnings. Changes inside images,
  graphics and layout on digital pages are outside scope.
- **Overlay** requires the two original `.pdf` files and compatible page
  counts, frames and evidence boxes. A CropBox that changes the frame pdf.js
  sees, or a non-PDF file such as DOCX, causes refusal. See the
  [sourced limits table](docs/PRODUCT-LIMITS.md) for the full conditions.

### EXPERIMENTAL OCR limits, measurements and practical advice

- **Automatic trigger and bypass cases**: Plain text and digital text-layer
  PDFs are the supported paths. When system Tesseract and the Python OCR
  imports are available, **EXPERIMENTAL** Option A runs OCR automatically on
  pages with a detected image where the extractor returns no non-empty text
  after NUL removal and whitespace trimming. Any page where the extractor
  returns non-empty text after NUL removal and whitespace trimming (including a
  scan with a text-yielding stale hidden OCR layer) bypasses OCR and stays on
  the digital path; `DIGITAL_IMAGE_PAGES` lists it only when an image is also
  detected, without checking the image's contents.
- **Page cap, budget and uncertified values**: Eligible scan pages are capped
  at **20 pages** across both uploaded PDFs; **21 or more** returns **HTTP 422
  `OCR_PAGE_LIMIT_EXCEEDED`** (**Tài liệu có quá nhiều trang scan cần OCR (tối
  đa 20 trang mỗi lần so sánh).**). **EXPERIMENTAL** OCR has up to **20 s**
  within the 30 s worker budget (reserving 5 s before the job deadline). An
  HTTP 200 comparison can report `COMPLETE` even when `ocr.processing_status`
  is `INCOMPLETE` (`OCR_INCOMPLETE`), so always check **{N} cảnh báo** (when
  present) for document and page OCR warnings—even when no clauses were
  extracted—alongside the clause review filters (**Cần xem lại** with its count
  in the summary strip when clauses exist, or **Cần xem ({N})** in the tree
  when the review count is positive). Critical OCR values (numbers, currency
  amounts, dates, percentages, negations, confusable characters and table
  cells) are **never certified**, even when multi-pass OCR readings agree.
- **Measured results on code revision `6223526`** (same `app/`, `frontend/`,
  `tests/`, and `requirements.txt` as `aedd/final-candidate`; see
  [experiments/FINAL-CANDIDATE-STATUS.md](experiments/FINAL-CANDIDATE-STATUS.md);
  Tesseract 5.5.0 `vie+eng`,
  Python 3.14.4; **48 unique source pages from 2 digit-heavy PDFs**—24 dense
  Vietnamese pages with a digital text reference and 24 physical historical
  pages with a noisy hidden-OCR reference—each compared as clean scan vs
  **simulated re-scan**; **small sample, not a population estimate**):
  - **Dense Vietnamese scanned pages**: returned **no OCR text** through the
    API within the **20 s** budget in **24/24 pairs** (`0/48` uploaded pages)
    and were reported `INCOMPLETE` (`OCR_INCOMPLETE`) with review warnings. In
    a separate dense-page sweep (1, 2, 3, 4 and 6 pages per side, 3 rotations
    each), no size completed OCR, including 1 page per side (`10.97–11.18 s`,
    0 OCR lines, review required).
  - **Physical historical pages**: returned OCR text on both sides in
    **13/24 pairs** (`3/12` baseline, `10/12` fresh; the other `11/24` were
    `INCOMPLETE`, and all `24/24` required review).
  - **False `MODIFIED` across re-scans**: whenever OCR text existed on both
    sides of a re-scanned page, a false `MODIFIED` clause was reported in
    **13/13 pairs** (`13/48` total pairs, on identical underlying content).
  - **Digit accuracy**: through the API across both renderings, exact
    digit-token accuracy was **0/2630 (0.0%)** on dense Vietnamese pages
    (empty timeout output counted as missing) and **497/1578 (31.5%)** on
    physical historical pages against the noisy reference (`14.2%–14.6%`
    baseline, `61.1%–61.5%` fresh). Without the API pair cutoff, standalone CLI
    OCR matched `69.4%–82.0%` (`2000/2630`, `76.0%`) of Vietnamese digit tokens
    and `64.1%–75.0%` (`1090/1578`, `69.1%`) of physical digit tokens.
    Critical-token review coverage was `100.0%` (`0` silent errors).
  - **Single-edit tamper cases**: only **1/6** tamper edits was detected at the
    target clause; the other **5/6** were `INCOMPLETE` and received
    **page-level review**; **0/6** were silently passed.
  - **Cap check, latency and memory**: a **20-page** (`10+10`) mixed-source
    request returned HTTP 200 `INCOMPLETE` with text on `0/20` pages (`11.84 s`,
    `441.5 MiB` peak RSS); a **21-page** (`10+11`) request returned **HTTP 422
    `OCR_PAGE_LIMIT_EXCEEDED`** (`0.42 s`). Across the 48 paired API requests,
    median latency was **~10.8 s** (`10.84 s`, range `10.58–20.75 s`; mean
    `6.65 s` per uploaded page) and peak sampled API process-tree RSS was
    **~496 MiB** (`495.7 MiB`).
- **Practical advice**: Plain text and digital text-layer PDFs (where contract
  terms are digital text rather than embedded images) are the supported input
  paths; even on digital PDFs, changes inside images, graphics, and layout are
  outside scope. Treat scanned PDFs only as a flagged aid, never as an
  automated check. Because any page where the extractor returns non-empty text
  after NUL removal and whitespace trimming (such as a scan with a text-yielding
  stale hidden text layer) bypasses OCR, and `DIGITAL_IMAGE_PAGES` requires a
  detected image and does not check image contents, reviewing flagged pages and
  values alone cannot establish that a scanned comparison caught all changes:
  check the original documents directly wherever a comparison depends on scanned
  or image-based content.

## Verification

Run these from the repository root after installing dependencies.

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider
npm --prefix frontend test
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run build
```

In PowerShell, replace `.venv/bin/python` with
`& .venv/Scripts/python.exe` and `npm` with `npm.cmd`.

Automated backend suite, frontend (`vitest`, `tsc`, `oxlint`, `build`),
clean-clone install, secret scan and third-party scan results are not claimed
against `6223526`; see
[Verification on final commit](experiments/FINAL-CANDIDATE-STATUS.md#verification-on-final-commit),
which the release verifier populates with measured results once the final
documentation commit (diff based on `95aabb5`) is created. Earlier
revision-scoped evidence—**EXPERIMENTAL** OCR measurements on `6223526`, demo
walkthrough verification on `42e56dc`, and **APPROVED** browser Final
Acceptance on `42e56dc`—is tracked in
[experiments/FINAL-CANDIDATE-STATUS.md](experiments/FINAL-CANDIDATE-STATUS.md).
Windows execution was not verified on this host.

The legacy API compatibility script, `python -m experiments.check_phase_a_compat`,
accepts `--revision` to compare against a local Git revision. The research
data check, `python -m experiments.check_alignment_data`, requires the
dataset manifest and corpus described in the research workflow. That data
was unavailable in this checkout.

See the [implementation report](docs/implementation/mission7-report.md),
[research workflow](data/mission7-research-workflow.md), and
[additive API changes](docs/API-ADDITIVE.md).
