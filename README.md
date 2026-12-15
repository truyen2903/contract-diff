# ContractDiff

ContractDiff compares two versions of a Vietnamese contract from pasted plain
text or two uploaded `.pdf` files.

For scans and hybrid PDFs, the server automatically recognizes image pages with
fewer than 20 non-space text characters. Other pages keep their text layer.
OCR runs offline on the server CPU. Install Tesseract 5 and Vietnamese data
(`sudo apt install tesseract-ocr tesseract-ocr-vie` on Ubuntu). On Windows,
install Tesseract with Vietnamese and put it on PATH or set
`CONTRACTDIFF_TESSERACT` to the executable. Confirm `tesseract --list-langs`
includes `vie`. Set `CONTRACTDIFF_OCR=0` to disable recognition.

**Bản gốc** shows the original PDFs. **Song song** compares aligned clauses.
Check amounts, signs, dates, rates, negation and accents against the images.
A failed page leaves part of the comparison unresolved. A green or empty diff
cannot certify text on an unreadable page. See [resource limits and local
text cache](docs/OCR-RESOURCES.md) and the [OCR guide](docs/OCR-BANGOC.md).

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

Use synthetic material for the demo. In **PDF (kể cả bản scan)** mode, load
`tests/fixtures/contract_old.pdf` under **Phiên bản cũ** and
`tests/fixtures/contract_new.pdf` under **Phiên bản mới**. Click
**Phân tích phiên bản**. Open the change from 12.000.000 to 15.000.000 đồng.
In **Bản gốc**, select a change to inspect the clause and switch sides.
For a scan, select an OCR line to inspect its source image, correct or
confirm the text, save it and choose **Cập nhật so sánh**. Saved edits
survive switching to **Song song**. Only the updated comparison reflects them.
Check page warnings even when no clause changes are listed.

For **Văn bản** mode, paste `ĐIỀU 1. Giá trị hợp đồng là 100.000.000 đồng.`
and `ĐIỀU 1. Giá trị hợp đồng là 120.000.000 đồng.` into the old and new
fields. Use **Song song** to inspect the differences.

**Xuất báo cáo** asks for confirmation in a browser prompt (**Báo cáo HTML
chứa nội dung kết quả so sánh. Bạn có muốn tải xuống không?**) before
downloading a standalone HTML file (capped at 4 MiB, with a truncation notice
if entries are omitted) that contains contract text. Keep it
local and handle it like the originals. It stays on disk until removed and
makes no network calls when opened. With the default setup, the app only calls
the local backend and serves browser assets locally.

## Product limits

- PDF upload accepts `.pdf` files only, up to 15 MiB and 100 pages per file
  (31 MiB request body cap). Text mode accepts up to 500,000 characters per
  version. After OCR, the comparison worker has one 30-second deadline, two worker slots per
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
- OCR defaults to 30 scanned pages per file with a 60-second page deadline
  and a 600-second file deadline. The cache under `~/.cache/contractdiff-ocr`
  contains recognized contract text. Restrict access and clean it under your
  retention policy.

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
