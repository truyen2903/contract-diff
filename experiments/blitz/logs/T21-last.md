Stopped at U2 as requested. The existing test at `frontend/src/semanticStage.test.tsx:136` requires the exact label `Semantic chưa đánh giá`. Translating that label requires updating the assertion. [BLOCKERS-T21.md](/home/truien/contract-diff-ui/frontend/BLOCKERS-T21.md)

| Item | Status |
|---|---|
| U1 · Friendly API errors | Not done |
| U2 · Vietnamese labels and HTML export | Blocked by the existing assertion |
| U3 · Change navigation | Not done |
| U4 · Stage-wide budget warnings | Not done |
| U5 · Table scroll hint | Not done |

The blocker note is the only file changed. Added **0 tests** and ran **0 tests**. `tsc`, `oxlint`, `vitest`, and `vite build` were not run because implementation stopped at the blocker. No commit or push.