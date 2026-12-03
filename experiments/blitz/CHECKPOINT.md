# BLITZ checkpoint
- 2026-12-04: worktree /home/truien/contract-diff-table-diff @ cfee62a (aedd/table-diff-improvements).
- Baseline: 1630 passed, 5 skipped, 2 failed (full run); the 2 pass alone (investigation in flight).
- PROVIDER: agy gemini-4-carbon-high -> HTTP 403 PERMISSION_DENIED "service disabled in this account" (non-retryable, id 7b00b201-...). Not worked around. Failover: Codex = implementer, Claude = independent reviewer/gate. Re-check agy only if user restores access.
- T1 (harness + noisy dataset + ground truth) -> codex.
- Track A: 5 public PDFs in experiments/blitz/real_contracts/ (MANIFEST.json). 2 real public tender/quote docs (04 langson 129 tables, 05 nghean 8), 3 public templates (01, 02 prose-heavy, 03). No signed contracts; no DOCX. Use for extraction/noise robustness; labelled pairs come from the synthetic generator + edits on copies.
- Flaky investigation done (experiments/blitz/flaky_investigation.md, by subagent; not yet independently reproduced by orchestrator beyond my 1 isolated pass each): layer_a = timing race (0.1s RSS poll vs ms-long 160MiB alloc job; RLIMIT_AS cap 1536MiB not overridden); m4_2 = wall-clock ratio <=2.5 too tight (observed 2.52-2.55x). No cross-test pollution found. NO fix applied: proposals touch test timing/acceptance bounds -> needs deliberate decision, deferred, off the Table Diff critical path.
