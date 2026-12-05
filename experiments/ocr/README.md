# ContractDiff OCR evaluation

Run these commands from the evaluator checkout. All tools run offline.

```bash
python -B -m experiments.ocr.generate
python -B experiments/ocr/evaluate.py --baseline --report experiments/ocr/baseline.json
python -B experiments/ocr/evaluate.py --impl-root /path/to/implementation \
  --python /path/to/implementation/.venv/bin/python \
  --report experiments/ocr/implementation.json --fail-on-silent
python -B -m pytest -q -p no:cacheprovider \
  --basetemp=experiments/ocr/.review/pytest tests/test_ocr_eval.py
```

The evaluator runs `python -m app.extractors.ocr --pdf FILE --out OUT.json` from
the implementation checkout. It uses the evaluator's Python by default. A run exits
nonzero on CLI failures or output schema issues. Add `--fail-on-silent` to make
silent critical errors fail the run as well. A failed or missing page still contributes
all of its expected text and critical tokens to the denominators.

Generation uses Pillow and local DejaVu Serif and Noto Serif fonts for scanned pages,
with Cairo and local DejaVu Sans for the mixed fixture's digital page. Fontconfig
checks glyph coverage. Poppler supplies `pdfunite`, `pdfinfo`, `pdftotext` and
`pdftoppm`. Resource measurements use GNU `/usr/bin/time`. The baseline runs
Tesseract 5.5.0 with `eng+vie`, 200 DPI, PSM 3 and one OpenMP thread. It uses the
rendered crop box as-is and uses Poppler text on pages with a digital text layer.
The generated fixture set is byte-identical on repeat runs with the same local
fonts and toolchain.

## Reference data and scoring

The generated corpus has 12 PDFs and 13 pages. It includes clean controls in both
languages, skew, blur, low contrast and noise, low source DPI, baked-in raster
rotation, PDF rotation metadata, a digital-plus-scan document, bordered and
borderless tables, confusable digits, and negation. Scan pages contain image objects
with no text layer. Ground truth stores the glyph-ink word envelopes from before blur
and noise, transformed into the scan's original PDF frame, together with critical
spans and cell rectangles. Geometry is in PDF points with a top-left origin on the
unrotated crop box, before applying the PDF's display rotation.

- CER and WER are micro-averaged Levenshtein rates after Unicode NFC and whitespace
  normalization. WER uses whitespace-delimited tokens and counts reading-order
  changes.
- Number, money, date and percent each have an exact reference-slot score. Decimal
  punctuation, signs, leading zeros and currency symbols are material. Negation
  requires the same marker after case and apostrophe normalization. The evaluator
  checks both page text and word evidence and reports unexpected critical tokens
  separately. Contextual edit alignment uses box overlap to resolve ties.
- Mean word IoU uses one-to-one geometric matching, independent of text and reading
  order. Missing boxes contribute zero. The report also gives the share of reference
  word boxes with IoU at least 0.5.
- Table-cell accuracy compares the text of words centered in each annotated cell,
  including empty cells. A row or column passes the placement check if all its cells
  contain exactly their geometrically matched words at a word IoU of at least 0.25.
  These placement checks use reference cells because the OCR interface has no
  table or cell objects.
- Per-PDF wall time includes process startup and rendering. GNU time measures Linux
  peak RSS in MiB for the largest observed process in the invocation. The overall
  report sums wall times and takes the maximum RSS across PDFs. It also retains the
  implementation's self-reported timing and memory fields.

## Silent errors and warning locations

A wrong, missing or unexpected critical token is silent if a linked word claims
verification or the evaluator cannot attribute a warning to the token. Confidence
does not change this rule. The evaluator checks for two distinct agreeing
configuration labels on verified words. Labels alone cannot establish independence.

The shared interface gives warnings as page-level strings. The evaluator recognizes
the following location conventions for attribution.

- `OCR_UNVERIFIED line=4 word=7 readings disagree` refers to a detected word by
  its one-based indices in the OCR JSON.
- `OCR_UNVERIFIED bbox=[120,40,165,54] illegible` refers to a region in the shared
  PDF coordinate system. It needs at least 0.25 IoU with the relevant token box.
- `OCR_UNVERIFIED token=$10.00` can identify a unique missing reference literal
  on a transcript-only page when there is no linked evidence word.

Other warnings remain visible in synthetic page reports. Unscoped warnings receive
no credit for a particular critical error. Location attribution is an evaluator
convention because the CLI schema does not define a warning location field.

## External real scans

Use `--real-dir /path/to/approved/scans` for a real-only run. Add
`--fixtures experiments/ocr/fixtures` to report both corpora separately. For each
PDF, supply a UTF-8 sidecar with the same stem.

- `contract.txt` contains the hand-corrected text in reading order, with literal form
  feeds between PDF pages. The evaluator verifies the page count. Common
  English and Vietnamese critical forms are inferred from the text.
- `contract.truth.json` can supply explicit annotations. Its `pages` array uses
  one-based `page` and `text` fields. Optional `words` list the whitespace-delimited
  tokens in order, with a `text` field and optional `bbox`. Optional `critical`
  entries declare `kind`, `start`, and `end`. Optional `cells` entries declare
  `table`, `row`, `column`, `bbox`, `text`, `start`, and `end`. Spans use
  zero-based, end-exclusive word indices. Generated sidecars provide examples.
  Transcript-only pages have no coordinate or table score.

The runner passes the original PDF paths directly to the CLI. Real-data reports
use anonymous document IDs and omit paths, OCR text, transcript text, warnings and
boxes. Intermediate OCR JSON is removed when the evaluator exits normally.

## Limits of this run

The recorded baseline used synthetic pages only. No approved real scans with
hand-corrected transcripts were supplied. Reused templates support controlled
quality comparisons and provide limited layout diversity. Severe text loss or
reordering can make slot attribution ambiguous, and inferred critical spans cover
common forms rather than every contract notation. The report includes the evidence
for each synthetic critical error so those cases can be reviewed. The adaptive OCR
implementation has not been benchmarked in this worktree.
