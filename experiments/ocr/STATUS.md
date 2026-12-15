# Branch aedd/ocr-candidate: UNAPPROVED work in progress. Do not merge, do not treat as stable.
Adaptive OCR stage 1 (CLI: python -m app.extractors.ocr), not wired into the comparison API, on top of aedd/ui-candidate.
Design: critical tokens read by OCR (money, number, date, percent, negation, table cells) are never certified; all need human review.
Independent synthetic evaluation (12 PDFs, 13 pages): CER 0.59%, WER 3.18%, number 96.0, money 65.1, date 100, percent 93.6, negation 96.9, table cells 84.4, silent critical errors 0 of 26 (achieved by flagging, not by better reading).
Never tested on real scanned documents.
Review: Codex rejected e6eebb5, 0b4b804 and 9f8e782. The review of this redesigned version did not finish (stopped by the provider's content filter); there is NO verdict. No other review substitutes for it.
Dependencies: numpy and opencv-python-headless are required.
