# Table-Diff BLITZ

From the repository root, run:

```sh
PY=/home/truien/contract-diff/.venv/bin/python
"$PY" -B experiments/blitz/gen_pairs.py
"$PY" -B experiments/blitz/run_eval.py --tree /home/truien/contract-diff-int --label baseline-int
"$PY" -B experiments/blitz/run_eval.py --tree "$PWD" --label candidate-start
```

Eight synthetic Vietnamese contracts have three pages per revision, three logical tables per pair, and a fixed seed.
Fixture PDFs live under `pairs/<pair>/{old,new}.pdf`. Generation defaults to Playwright Chromium `page.pdf()`.
The saved run used `gen_pairs.py --renderer cairo` because Chromium startup failed in the managed sandbox.
That fallback renders the same fixture HTML subset using the host's Cairo/Pango bindings. Use the same renderer for a fair rerun.
Both renderers give the PDFs selectable text. Regeneration overwrites the generated corpus and its layout coordinates.

**Holdout rule.** Never use the three `holdout: true` pairs to tune the algorithm or its thresholds. Use the five dev pairs for iteration.

Each `ground_truth/<pair>.json` records the seed, split, renderer, and logical tables. The generator's pre/post edit state defines the oracle.
Per-table mappings contain old/new table IDs and indices, plus row and column identities with zero-based indices and null for additions/deletions.
`expected_changes` includes body-cell addresses, values and kinds (`numeric`, `text`, `added`, `deleted`).
A null value means the cell is absent. An empty string means the cell exists and is blank. Structural changes count populated cells once.
`expected_non_changes` includes unchanged cells and flags explicit formatting-only probes. Header replicas are layout.
`layout` stores each physical panel's page and table, row, and column positions in PDF points from the page's top left.

The evaluator runs the API's `compare_structured_pdf_files` job in one fresh, sequential child per pair with the chosen tree on `PYTHONPATH`.
The job uses `extract_pdf_lines`; a separate `extract_pdf` diagnostic records plain-text extraction coverage.
The scorer grounds engine spans in fixture coordinates and requires exact addresses and values after whitespace normalization.
It expands row and column add/delete reports to populated body cells. Duplicate logical predictions across fragments count once.
A table match needs a grounded, non-refused pairing of its logical IDs. A strict pass also requires all row, column, and cell predictions to match.
`results/<label>.json` includes artifact hashes, per-pair evidence, micro and category scores by split, timings, RSS and available budget counters.
Wall time includes subprocess startup and diagnostics. Job time measures the structured comparison alone. RSS is the worker's Linux peak.
Each worker has an 8 GiB address-space cap. `results/<label>.md` is the compact verdict table.
