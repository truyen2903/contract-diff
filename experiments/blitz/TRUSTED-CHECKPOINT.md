# Trusted checkpoint (orchestrator determination, 2026-12-05)

9aec479 is NOT a baseline. It is the merge of the UI branch at 25c8d26 (T21) done before review; Codex later rejected that UI state (T22, T23, T26-conditional).

## Evidence available
- No commit on `aedd/table-diff-improvements` has a gate-grade APPROVED verdict: the Review Gate did not exist. Feature increments T10-T20 each had an independent review (Codex reviews agy/Claude work; Claude verified Codex/agy work) whose findings were fixed in follow-up tasks, and the full suite was re-run each time, but those reviews are in session logs, not in a ledger.
- fd1db29 (T20 review fix) is NOT a valid checkpoint: it removed a read-only alias still imported by an existing test and broke collection (fixed in 3c972ae).

## Determination
Nearest trusted checkpoint = **3c972ae** (first green commit after T20 and its review fixes; backend 1940 passed / 5 skipped, frontend 61 passed at that commit). Caveat, stated plainly: the last two commits (fd1db29 config bounds, 3c972ae alias restore + test de-flake; 5 files, ~60 changed lines) were authored by the orchestrator in response to a review and have no independent re-review.
Action: after Review Gate v2 is approved, request a scoped Codex review of `1861514..3c972ae` through the gate. Until then 3c972ae is "trusted with caveat", not "approved".
Plan for the protected branch: rewind it to 3c972ae (pure rewind, logged override) immediately before the first gated merge, keep a backup ref to 9aec479, and merge the UI work only as an approved exact hash.
