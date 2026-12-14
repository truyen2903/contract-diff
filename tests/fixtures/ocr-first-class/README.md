# Synthetic browser fixtures

These PDFs contain invented sample clauses, drawn from scratch. The old scan has four physical pages with a real text layer on page 3 and raster-only content elsewhere. The new scan is raster-only. The digital PDF has a text layer. The PNGs show the source content at 640 × 400. In the mock recognition transcript, page 2 deliberately reads `1O` where the raster shows `10`. The fixture is for browser behavior and does not measure OCR accuracy.

`browser.json` describes the mock recognition and intake responses. The HTTP mock derives revisions, spans, attempts, reviews and scoped AEDD responses from browser requests. Live mode uploads the same PDFs and uses the actual backend responses.
