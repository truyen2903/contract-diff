# Branch aedd/ui-candidate: CANDIDATE, not stable, not gate-approved
Content: additive API fields, UI redesign, inline and full-document views, synthetic edge pairs 49-60. Snapshot of local commit 833ffea on top of aedd/basic-verified; third-party-derived fixtures and result files are not included.
Verification on this branch: backend 1967 passed, 10 skipped; frontend tsc, vitest 157/157, vite build. Real-browser checks were run on the local source commit.
Review state:
- Frontend: Codex gate reviews rejected earlier hashes (4c68696, 8cdb579, 6f2d75b, 8c5c8f6). Later fixes got an independent Claude Sonnet review of 833ffea: CONDITIONALLY APPROVED with 5 low findings (fallback old-text column omits projected table text; negative selection after mode switch; heading levels in table cards; unaligned nodes counted only in the full-document view; a bare top-level warning folded under a page-scoped one). This is not a gate approval.
- Backend additive API: verified by the coordinator's tests only; no independent gate review.
Not included: OCR (local branch, review rejected), large-document limits (local branch).
