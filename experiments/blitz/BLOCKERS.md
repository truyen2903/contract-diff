# T2 blockers

## Borderless PDF rowspans

In DEV 01–05, the shared location label shifts between the first two body rows when those rows swap. One PDF revision has no ruling for the cell, and the extracted text and coordinates show the same geometry as a populated cell followed by an intentional blank. The parser preserves the observed blank and the diff reports the two location changes. Inferring inheritance from adjacent values would also suppress genuine edits to blank cells. The scorer counts two extra cell reports per DEV pair for these rowspans. Every expected numeric and text edit is retained, and the explicit formatting-only probes produce no cell reports.

## Full-suite verification

The full suite timed out after 60 seconds in `test_zero_length_anchors_and_wire_exact_http_serialization` while entering Starlette's `TestClient`. A minimal FastAPI endpoint with no ContractDiff imports also stalled in this environment. The two documented flaky tests were unreached. Separate parser, alignment, structured-job, and change-evidence selections passed 259 tests.

## Holdout measurement

The final holdout aggregate has four exact cell misses, including two numeric misses. The holdout restriction prevents investigating those misses during T2.
