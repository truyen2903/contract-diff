# aedd/basic-verified: status (2026-12-05)

**Basis:** the trusted checkpoint `3c972ae` of `aedd/table-diff-improvements` (T10-T20: Text/Structured/Table/Mixed diff engines, parser fixes, risk/export, large-document work, demo). History is the same chain of commits with the exclusions below (hashes differ because third-party fixtures were removed from the commits that introduced them; the tree is otherwise identical to 3c972ae, 77 files removed, none modified except one test helper).

## What "verified" means here (stated plainly)
- NOT gate-approved: the Review Gate did not exist when these commits were made, and no commit has a `VERDICT: APPROVED <hash>`.
- Each feature increment T10-T20 had an independent review whose findings were fixed (Codex reviewing Antigravity/Claude work, Claude verifying Codex/Antigravity work); 3c972ae is the first green commit after the last of those fixes. Caveat: the last two commits (config bound parsing, alias restore + de-flaked test) were not reviewed independently.
- Tests on THIS branch tip: 1935 passed, 10 skipped, 1 warning in 99.07s (0:01:39); frontend: tsc clean, vitest 55 passed.
- Not merged to main. Not a release. No "stable" label.

## Excluded on purpose (public repository)
Fixtures that reproduce excerpts of third-party public tender documents (licence not established): `experiments/blitz/pairs/17..40-*`, `ground_truth/17..40-*.json`, `real_contracts*/` manifests, `gen_holdout2/3/4.py`. They are also the blind-holdout material. Five tests that need them skip with a reason; all assertions are unchanged. Result files under `experiments/blitz/results/` still contain per-cell values from those pairs (quoted item names and prices from public notices): listed for the owner's decision.

## Not included (separate branches / local only)
Candidates awaiting review or rejected: `aedd/ui-fixes` (T27/T28, conditional), `aedd/api-additive` (error.side, column ambiguity warning; part 2 in progress), `aedd/edge-cases` (dev5 data), `aedd/edge-col-guard-rejected` (rejected), `aedd/review-gate` (frozen process tooling).
