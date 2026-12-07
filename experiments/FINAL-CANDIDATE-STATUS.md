# Branch aedd/final-candidate-snapshot: INTEGRATION CANDIDATE, not merged to main

Content: filtered snapshot of local commit 38ba285 (`aedd/final-candidate`) on top of `aedd/large-docs-candidate`. Fixtures and result files derived from third-party public tender documents are not included; the tests that need them skip with a reason.

## Components and reviews (each reviewed by an engineer who did not write it)

| Component | Local commit | Implemented by | Reviewed by | Verdict |
|---|---|---|---|---|
| SEC15B Linux R9 worker close guard | 0cd90aa | Codex | Antigravity | APPROVED |
| Move/renumber risk review (RISK-MOVE) | c74bfcf | Codex | Antigravity | APPROVED |
| Large documents 50-100 pages | 852efee | Codex | Antigravity | APPROVED (with the documented residual below) |
| Merge of large documents into the candidate | 1c3eaf1 | Codex | Antigravity | APPROVED |
| Git-diff style full-document UI, F3 delta | e271a88 | Codex (F3); Antigravity (5f97bff, F1, F2) | Antigravity (F3); Codex (5f97bff, F1, F2, all rejected, fixed in F3) | F3 delta APPROVED |
| Overlay Diff (pdf.js, local rendering) | 33c8e5f | Codex | Antigravity (includes a Chromium end-to-end check) | APPROVED, 3 low findings |
| Benchmark harness fix | e479b73 | Codex | Antigravity | APPROVED |
| Overlay test cold-start fix | b622f59 | Codex | Antigravity | APPROVED |
| OCR option A (scanned pages only, image-page list, text-only scope notice) | 4fa7829, merged in 38ba285 | Antigravity | Codex | APPROVED after one fix round. The earlier OCR-API design was rejected three times (5677e33, 3a36d35, 93f6dd7) and replaced. |

Open governance item: the UI and the candidate as a whole have parts written by both engineers, so no single independent reviewer has approved them as a whole. This needs an owner decision.

## Verification on the local candidate (38ba285)

- Backend with OCR dependencies: 2239 passed, 6 skipped. Without OCR dependencies (tests/test_ocr_*.py excluded): 2119 passed, 6 skipped. This snapshot: see the commit message.
- Frontend: tsc, oxlint, vite build OK; vitest 198/198. A cold-cache timeout in overlay.test.tsx was fixed in b622f59.
- Large documents (experiments/limits/acceptance.py, synthetic PDFs, real worker, production limits): 15/15 cases complete, no silent loss, deterministic. Prose and heavy-change documents COMPLETE up to 100 pages (3.7 s or less). Many tables: COMPLETE at 50 and 75 pages, PARTIAL at 100 pages (5.7 s). Near-duplicate clauses: PARTIAL at 50-100 pages (6.4 s or less). Hostile input REFUSED in 0.25 s. Peak RSS 156 MiB or less.
- Large-document results above were re-measured on 38ba285 with the same outcome.
- Manus text dataset: development split 55/55 changes detected, 55/55 risk surfaced (also on 38ba285). Holdout split, first and only run, on app code 33c8e5f before OCR was merged: 37/37 detected, 37/37 surfaced, 0 errors. The holdout has no clean pairs, so false alarms are not measured; 3 table-only pairs are excluded.
- Edge probe: identical output to the approved RISK-MOVE commit, before and after the OCR merge.

## Known residual risks

- PDF preflight: padding paid for by cheap fake output still costs about 13-17 s per file, bounded only by the 30 s worker timeout and the memory limits (experiments/limits/REPORT.md).
- Overlay refuses PDFs whose CropBox is smaller than the MediaBox; the change symbol can cover the first characters of a highlighted line.
- Moved-text spans are omitted when more than 25% of a deleted clause did not move, and for labelled lines (a), b)); the move link remains.

## OCR scope (owner decision pending)

- OCR runs only on pages where the extractor finds an image and no text. Any extracted text wins, including hidden or stale text layers over a scan.
- Images, layout and graphics on digital pages are not compared. Every PDF result shows a fixed notice saying that only text is compared. A review warning lists the digital pages that contain images.
- OCR text is review-required evidence with page and box in the same frame as digital text. Up to 20 OCR pages per request; above that, HTTP 422.
- OCR needs the `tesseract` binary with Vietnamese and English data, plus numpy and opencv-python-headless (requirements.txt). Without them, OCR is reported as unavailable in the result warnings.
- The owner still has to choose the OCR guarantee: text only with the notice (C), C plus image-page list (A, implemented here), or rendered-page comparison (B, not implemented).
