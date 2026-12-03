# Table-Diff BLITZ

From the repository root, run:

```sh
PY=/home/truien/contract-diff/.venv/bin/python
"$PY" -B experiments/blitz/gen_pairs.py --renderer cairo --wide-only
"$PY" -B experiments/blitz/run_eval.py --tree /home/truien/contract-diff-int --label baseline-int-wide --aggregate-holdout
"$PY" -B experiments/blitz/run_eval.py --tree "$PWD" --label candidate-t2-wide --aggregate-holdout
```

Pairs 01–08 are the original synthetic Vietnamese contracts with three pages per revision, three logical tables per pair, and a fixed seed.
Pairs 09–16 use deterministic edit scenarios with one to six logical tables per revision, three to twelve columns per table, and one to three pages.
Fixture PDFs live under `pairs/<pair>/{old,new}.pdf`. Generation defaults to Playwright Chromium `page.pdf()`.
The saved fixtures use Cairo/Pango, which renders the same fixture HTML subset with selectable text.
Use `--wide-only` to regenerate 09–16 while leaving the original files untouched. Omit it to regenerate the full corpus.

**Holdout rule.** Use 01–16 for iteration. The evaluator reads the split overrides in `ground_truth/splits/`. Pairs 06–08 are DEV (dev2) and pairs 13–16 are DEV (dev3). The overrides preserve the legacy truth files and PDFs byte for byte. The `--dev-only` filter uses the effective `holdout` flag.

Pairs 17–24 are holdout2 and are reserved for aggregate evaluation with `--aggregate-holdout`. Keep their per-pair results out of reports and exclude them from algorithm and threshold tuning. Regenerate just these pairs with `"$PY" -B experiments/blitz/gen_holdout2.py`. The generator verifies the four source PDFs against `real_contracts/MANIFEST.json` before extraction. Each oracle records the source filename, SHA-256, and 1-based PDF pages, plus the zero-based detected table index and first body row per page.

The holdout2 OLD revisions reproduce selected table excerpts, including blank bid fields, source wording and number formats, and supported cell spans. Cairo reflows text and may repaginate the tables. The Lang Son scope uses service lines 1–33. The Nghệ An software table starts at feature 5 and includes the page 5 continuation. The oracle keeps identity through explicit edits. It counts stored body values once at their merge anchor, treats repeated headers and surrounding prose as layout, and uses edit lineage to resolve rows with identical labels or blank placeholders.

Each `ground_truth/<pair>.json` records the seed, split, renderer, and logical tables. The generator's pre/post edit state defines the oracle.
Per-table mappings contain old/new table IDs and indices, plus row and column identities with zero-based indices and null for additions/deletions. Whole-table replacements use distinct logical IDs and one-sided mappings.
`expected_changes` includes body-cell addresses, values and kinds (`numeric`, `text`, `added`, `deleted`).
A null value means the cell is absent. An empty string means the cell exists and is blank. Structural changes count populated cells once.
`expected_non_changes` includes unchanged cells and flags explicit formatting-only probes. Header replicas are layout.
`layout` stores each physical panel's page and table, row, and column positions in PDF points from the page's top left.

The evaluator runs the API's `compare_structured_pdf_files` job in one fresh, sequential child per pair with the chosen tree on `PYTHONPATH`.
The job uses `extract_pdf_lines`; a separate `extract_pdf` diagnostic records plain-text extraction coverage.
The scorer grounds engine spans in fixture coordinates and requires exact addresses and values after whitespace normalization.
It expands row and column add/delete reports to populated body cells. Duplicate logical predictions across fragments count once.
A table match needs a grounded, non-refused pairing of its logical IDs. A strict pass also requires all row, column, and cell predictions to match.
The current scorer consumes structured table diffs. Whole tables reported only as added or removed nodes have no structured table diff and their cells score as misses.
`results/<label>.json` includes artifact hashes, per-pair evidence, micro and category scores by split, timings, RSS and available budget counters.
Wall time includes subprocess startup and diagnostics. Job time measures the structured comparison alone. RSS is the worker's Linux peak.
Each worker has an 8 GiB address-space cap. `results/<label>.md` is the compact verdict table.
