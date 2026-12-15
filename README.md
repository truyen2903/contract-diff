# ContractDiff

ContractDiff compares two versions of a Vietnamese contract from pasted plain
text or two uploaded `.pdf` files. Plain text and digital text-layer PDFs are
the supported inputs. The upload tab is labeled **PDF kỹ thuật số**.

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
warnings even when there are no clause items.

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
  gốc (...)**). Image-only and empty pages can carry `EMPTY_OR_SCANNED_PAGE`.
  Changes inside images, graphics and layout are outside scope.
- **Overlay** requires the two original `.pdf` files and compatible page
  counts, frames and evidence boxes. A CropBox that changes the frame pdf.js
  sees, or a non-PDF file such as DOCX, causes refusal. See the
  [sourced limits table](docs/PRODUCT-LIMITS.md) for the full conditions.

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

See the [historical verification record](experiments/FINAL-CANDIDATE-STATUS.md#verification-on-final-commit) for results on earlier revisions.

The legacy API compatibility script, `python -m experiments.check_phase_a_compat`,
accepts `--revision` to compare against a local Git revision. The research
data check, `python -m experiments.check_alignment_data`, requires the
dataset manifest and corpus described in the research workflow in the private
project history. That data was unavailable in this checkout.

See the [implementation report](docs/implementation/mission7-report.md)
and the [additive API changes](docs/API-ADDITIVE.md).
