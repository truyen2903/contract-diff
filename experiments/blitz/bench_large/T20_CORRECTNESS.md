# T20 large-document correctness

## 500-page root cause

All 15 missed prose edits in the original NEW result were in unpaired annex nodes. B2 aligns nodes and computes word changes before B3 runs. B3's atomic fallback clears semantic evidence but cannot explain an already-unpaired annex or the earlier Myers approximation.

The parser's table end prepass used rows with multi-column word boxes to find the boundary before a heading. The PDF extractor can omit word boxes on a single-column wrapped cell while preserving its line box. Such a line prematurely ended the prepass's run. The following heading then went through T16's wrapped-reference guard as if it followed prose, and the preceding annex absorbed it and its contents. These differing multi-annex nodes were harder to pair, contained many more entities, and had larger word-diff gaps. The pre-existing geometry detector already knew how to attach the wrapped line when it was included in its input.

On pages 438–439 of the final NEW PDF, the table's penultimate physical line ends in “Chưa bao gồm thuế VAT”, and the next line contains only “8%”. The latter has a line box at x=676.7 and no word boxes. The original parser did not mark the table-to-heading boundary before “PHỤ LỤC 5.”. The fixed parser marked it. Checking the two pages around each heading reproduced the original acceptance of 4/12 OLD and 2/12 NEW headings and the fixed acceptance of 12/12 on both sides. The guard for wrapped prose references stays in place.

## Extractor A/B

Both child comparisons used the same final synthetic PDFs, current production code from `fd14bc2`, raised benchmark budgets, and the then-hard-coded 4,000-grid-cell parser cap. Workspace HEAD was `9b7f8f4`, which only adds the large-document benchmark artifacts above `fd14bc2`. For B, copy `app/` to scratch and replace `app/engines/entity_extractor.py` with `git show 71e7137:app/engines/entity_extractor.py`. The compatibility shim retains the current implementations of the helper imports `named_headings`, `canonical_cross_ref`, and `_starts_sentence_boundary` and the regex constants used by those helpers. Its wrapper accepts and discards `include_extensions` and `required_named_targets` when forwarding to the legacy extractor. All cap settings and other application modules are identical. The harness runs one child at a time with 12 GiB AS and a continuous 8 GiB MemAvailable gate.

| Extractor | Result | Prose numeric | Negation | Table edits missed with DELETED owner | B3 entities charged before failure |
| --- | --- | ---: | ---: | ---: | ---: |
| [Current](results/final-t20-ab-current-synth_500.raised.json) | PARTIAL, Myers and B3 pairing | 113/120 | 62/70 | 25 | 22,664 |
| [Pre-T15](results/final-t20-ab-pre-t15-synth_500.raised.json) | PARTIAL, Myers and B3 pairing | 113/120 | 62/70 | 25 | 22,661 |

The 25 count describes injected edits classified by their owning alignment. Several edits can share one owner. The pairing cap is per aligned row and was scaled from 256 to 256,000 in both children. Removing the added entity classes changed the number of entities charged before failure by three. Both errors and all 15 prose misses reproduced.

## End-to-end verification

| Run | Result | Prose numeric | Negation | Table edits | Row operations |
| --- | --- | ---: | ---: | ---: | ---: |
| [500-page OLD, historical raised](results/final-old-synth_500.raised.json) | COMPLETE | 120/120 | 70/70 | 39/160 | 13/50 |
| [500-page NEW, historical raised](results/final-new-synth_500.raised.json) | PARTIAL | 113/120 | 62/70 | 44/160 | 16/50 |
| [500-page NEW, historical raised with parse cap override](results/final-diag500-parse-cells.json) | PARTIAL | 113/120 | 62/70 | 130/160 | 40/50 |
| [500-page NEW, fixed raised](results/final-t20-fixed-synth_500.raised.json) | COMPLETE | 120/120 | 70/70 | 160/160 | 50/50 |

The fixed child used a parser override of 120,000 cells per document and the same raised alignment, B3, and table-diff settings as the historical comparison. It finished in 180.2 s at 1,308 MiB peak RSS and reported no limitations. Each side has 12 independently owned annex nodes. All 152 old nodes with the table header marker aligned to the new document, with 131 modified and 21 unchanged. The largest observed direct-entity pairing product was 154 × 154 = 23,716 against the raised per-row cap of 256,000. No row hit the Myers approximation cap.

| Production worker | Before | After |
| --- | --- | --- |
| 10-page synthetic | [PARTIAL](results/final-new-synth_10.prod_worker.json), per-row B3 pairing | [PARTIAL](results/final-t20-fixed-synth_10.prod_worker.json), per-row B3 pairing |
| 25-page synthetic | [PARTIAL](results/final-new-synth_25.prod_worker.json), entity total 515 > 512 | [PARTIAL](results/final-t20-fixed-synth_25.prod_worker.json), entity total 516 > 512 |

The 25-page entity total is the first attempted charge over the limit. The 10-page pair reaches its per-row pairing limit first. The parser fix leaves the B3 limits at their production values.

Production direct scoring found 8/8 prose numeric edits, 7/7 negation edits, 16/16 table edits, and 6/6 row operations on both pairs, matching the historical results. Every other scored category matched or improved, with 10-page annex move recall increasing from 1/2 to 2/2. [10-page result](results/final-t20-fixed-synth_10.prod_direct.json), [25-page result](results/final-t20-fixed-synth_25.prod_direct.json).
