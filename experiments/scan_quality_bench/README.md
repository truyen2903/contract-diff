# Independent Scan Quality Benchmark (`dev` & `test`)

Deterministic, offline Vietnamese scanned-document benchmark designed to evaluate OCR-to-diff FP reduction and zero-FN preservation without touching sealed holdout datasets (`faint`, `holdout_c`, `holdout_d`).

## Split Separation

`dev` and `test` are strictly disjoint across:
- Document templates and domain wording (labor/land/legal clauses vs. equipment/logistics/maintenance clauses)
- Typeface candidate pools — strictly disjoint with zero shared fallbacks (`NotoSerif`/`FreeSerif` + `NotoSans`/`FreeSans` in `dev` vs. `LiberationSerif`/`GentiumAlt`/`DejaVuSerif` + `DejaVuSans`/`LiberationSans` in `test`), validated at generation time and recorded in `answer.json`
- Numbers, dates, currencies, and planted edits
- Independent scan degradation profiles (DPI downsampling, JPEG compression, Gaussian blur, skew, additive noise, contrast lift) and random seeds (`101..116` vs. `501..516`).

## Coverage

Each split contains **8 pairs** (4 unchanged degraded controls + 4 edited adversarial pairs):
- Dense ruled tables with bracketed headers `[1]..[8]`, Roman numerals `I..IV`, fractions `1,5/7..6,5/7`, negative amounts, `%`/`‰`, and single-digit edits (`179.539→179.589`, `248.610→248.690`, `3,5/7→3,57`, `[2]→2I`, `I→1`, `II→11`).
- Wide 2-row tables with faint right-end horizontal rule shortfall and small decimals (`0,00336`, `0,00415`).
- Tall 24–26 row tilted ruled tables (`±0.45°–0.55°`).
- Dense Vietnamese legal/commercial prose with heavy stacked diacritics and minimal adversarial edits (`tổ→tô`, `cấm→câm`, `thuê→thuế`, `phạt→phát`, `giảm→giam`, `bán→bàn`, negation `không`, currencies `đ/₫/VNĐ/USD/EUR`, accounting parentheses `(15.000)→15.000`).
- Faint-rule tables and cell-move + amount edits (`79.199→79.799` alongside moved `145.000`).

## Usage

```bash
.venv/bin/python -m experiments.scan_quality_bench.generate /path/to/out
```

Evaluate `dev` during development; keep `test` untouched until final candidate verification.

1. Standard harness scoring (`experiments.ocr_bench.run_app_pairs`, fragment-based, compatible with `devrun.sh`):
```bash
/home/truien/cdv-shared/devrun.sh /home/truien/contract-diff-bangoc-ocr /path/to/out/dev /path/to/eval-dev
```
2. Row-anchored location verification (`experiments.scan_quality_bench.evaluate`, enforces `row_anchor` matching on every table edit so an edit detected on an unrelated row cannot receive TP credit):
```bash
.venv/bin/python -m experiments.scan_quality_bench.evaluate /path/to/out/dev /path/to/eval-dev/bodies
```
