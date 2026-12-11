# Edge-case work: decision record (2026-12-05)

Engine under test: d671a69 (unchanged on this branch; `app/` untouched). Data added: DEV pairs 49-60 (`gen_edge_dev.py`), dataset harness, clause probe.

## Measured, do not rework (VERIFIED)
Blank row inserted; one cell shifted; row swap + number change without ID column; twin tables swapped on a page; column swap + number change; 2-page borderless table; wrapped-column reflow; clause noise (whitespace/NBSP/CRLF); one negation/amount change in a 10-chapter document; appendix swap; article insert with renumbering and references.

## Limitations (not blocking; each is a safe failure: nothing is silently dropped)
- **57** same-header unrelated column added while another is deleted: engine pairs the two by header and reports many text changes. Candidate fix `aedd/edge-col-guard-rejected` (abe7447) was REJECTED by Codex: its crossing rule hides edits (swap + rewrite of columns) and its sampling is nondeterministic. Inherently ambiguous; a safe fix needs an ambiguity flag in the response (schema decision) rather than a silent unpair.
- **53** twin tables moved to another article: refused / flagged for manual review. Pairing them needs a target-node field on table diffs (F-2, schema decision); an implementation without it could show the wrong table, so it was not shipped.
- **54** group banner replaced by repeated label: grid parse + downstream, two layers; deferred.
- **58** one row split into two: row alignment is 1-to-1 by schema.
- **59** unrelated table replaced in the same article: engine correctly refuses to pair; the scorer counts it as missing.
- Clause level: a paragraph moved into another clause is shown as DELETED + MODIFIED (no "moved text" link; new field needed).

## Process note
Implementer reports are checked against per-pair numbers and the response schema before they count (the first fix report claimed two fixes; one did not work, the other was later rejected on independent review).
