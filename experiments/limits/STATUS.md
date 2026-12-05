# Branch aedd/large-docs-candidate: CANDIDATE, not stable, not gate-approved
On top of aedd/ui-candidate (see experiments/blitz/UI-CANDIDATE-STATUS.md). Adds size-tiered budgets so dense 50-100 page PDFs complete.
Reviews: Claude Opus (first version) and Claude Sonnet (hardened version a06abe3): both CONDITIONALLY APPROVED. No Codex gate review.
Open conditions:
- The near-duplicate gate can be defeated by about three edits per unit. Do not rely on REPORT.md wording that calls the tier hard to spoof; the time, memory and score-work ceilings are the actual defence.
- Slowest measured hostile refusal 26.19 s against the 30 s worker timeout; slower machines may time out (explicit 504).
- REPORT.md overstates which environment variables existed before; tier is logged only, not returned to clients.
