# ContractDiff

ContractDiff compares Vietnamese contract text and digital PDFs. It shows
structural alignment, semantic changes, review priorities and source pages,
and exports a standalone HTML report.

## Local demo

Use Python 3.14 and Node.js 24.15.0 or later within the 24.x line. From the
repository root, run the backend in PowerShell.

```powershell
python -m venv .venv
& .venv/Scripts/python.exe -m pip install -r requirements.txt
& .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, run the frontend.

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173
```

Open [the local app](http://127.0.0.1:5173). Leave `VITE_API_BASE_URL` empty
for the Vite proxy. Set `$env:CONTRACTDIFF_API_TARGET='http://127.0.0.1:8001'`
in the frontend shell if FastAPI uses port 8001.

Choose PDF mode and load `tests/fixtures/contract_old.pdf` and
`tests/fixtures/contract_new.pdf`. Submit, select the changed clause, check
the source page and the 12,000,000 to 15,000,000 VND change, then export.
Use the two text versions `ĐIỀU 1. Giá trị hợp đồng là 100.000.000 đồng.`
and `ĐIỀU 1. Giá trị hợp đồng là 120.000.000 đồng.` for the text demo.

On the results page, switch between **Hai cột** and **Hiển thị đè**.
The overlay includes change filters, optional review notes, and highlighted
insertions/deletions. It preserves extracted line breaks but does not
reproduce the original PDF's fonts, alignment, or page layout. Structured
table and relationship overlays appear when supplied by a compatible b3-v2
backend; the bundled b3-v1 backend continues to show text changes.

Use synthetic material for the demo. An exported HTML file contains contract
text and stays on disk until removed. The local app supports digital PDFs
with extractable text. The research corpus remains in preparation.

## Verification

```powershell
& .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
& .venv/Scripts/python.exe -m experiments.check_phase_a_compat
& .venv/Scripts/python.exe -m experiments.check_alignment_data
npm --prefix frontend test
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run build
```

See the [release report](docs/implementation/mission7-report.md) and the
[acquisition and evaluation workflow](data/mission7-research-workflow.md).
