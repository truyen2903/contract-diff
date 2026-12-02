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

## Support Matrix & Operational Boundaries (Phases 1–7)

| Capability | Status | Explicit Boundaries & Limits |
|---|---|---|
| Plain-text & digital PDF comparison (`/api/v1/comparisons/*`) | Supported | Digital text PDFs up to `15 MiB`, `100` pages, `500,000` total chars, and `200,000` decoded Unicode chars per page (`MAX_PDF_PAGE_DECODED_CHARS`); scanned/image-only PDFs emit `EMPTY_OR_SCANNED_PAGE` (no OCR). |
| Structured alignment & evidence (`/api/v1/comparisons/structured/*`, `b3-v2`) | Supported | Up to `3,000` structural nodes, `50,000` candidate pairs (exact E1/E2 pruning), `2,000,000` index postings, `5,000,000` score work, `8 MiB` compact payload. |
| Semantic entity extraction & risk floor (`S1`–`S8`) | Supported | Money, dates, durations, percentages, Vietnamese modalities, cross-references, H3a8 unexplained number/negation guard; `INCOMPLETE_BUDGET` marks rows `UNASSESSED` explicitly. |
| Adaptive routing & paragraph move detection | Supported | `EXACT_FAST_PATH`, `CERTIFIED_SHORTCUT` (`key_len >= 20` certified), `FULL_STRUCTURED`, wrap-invariant `PARAGRAPH_MOVE`. |
| Stage 3 relationship recovery (`SPLIT`/`MERGE`/`M:N`/`CROSS_TYPE`) | Supported | Bounded `MAX_RECOVERY_WORK = 500,000`; strict verbatim-only Rule 5 (`I-M7-1`) guarantees non-verbatim edits never downgrade member rows. |
| Structure-aware table diff (`PIPE`, `TAB`, `PDF_GEOMETRY`) | Supported | Isolated `MAX_TABLE_CELLS_TOTAL = 4,000` & `MAX_TABLE_ENTITIES_TOTAL = 2,048`; irregular/merged grids emit `REFUSED_IRREGULAR` without hiding baseline risks; overflow emits `INCOMPLETE_BUDGET` (`CRITICAL` floor) without blanking prose. |
| Fallback-safe diff (`F-16`), Unicode (`F-09`/`A-N7`), Worker isolation (`SEC-F15.2-B`/`F-17`/`F-18`) | Supported | Anchor-guided Patience + step-capped Myers (`DIFF_SEGMENT_APPROXIMATED` + `HIGH` floor on cap), combining-mark cap (`16`), OS memory cap (`768 MiB` commit / `1536 MiB` AS), safe owner-marker temp sweep, sanitized filenames, `4 MiB` CSP HTML report cap. |
