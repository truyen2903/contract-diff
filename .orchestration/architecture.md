# AEDD orchestration — ContractDiff (Revision 3)

Branch `aedd/integration`, worktree `C:/Users/Admin/contract-diff-aedd`, base commit
`6dd3d8c2d8628d587590ee83e3db9199897a3edf`.

## Isolation rules (all agents)

- Work only inside this worktree. The primary checkout `../contract-diff` is the
  demo copy for the thesis; agents do not edit it. Only the orchestrator fast-forwards
  verified commits into it after full Quality Gate passage, never pushing.
- `output/` is excluded by sparse checkout. The frozen pilot must not be read,
  edited, re-run or used to tune anything. No pilot IDs or pilot phrases in code
  or test data.
- Do not commit, push, merge, reset, stash or install packages during worker runs.
- Python: `C:/Users/Admin/contract-diff/.venv/Scripts/python.exe`.
- Never weaken, skip or delete an existing test without a recorded owner business decision
  (`DEC-F02-20261201`, `DEC-SAFE-20261201`). Never raise a resource limit or lower a matching
  threshold to make a benchmark pass.

## Role & Reviewer Policy (`DEC-REVIEWER-H3a7-20261201`)

- **Antigravity:** Master Orchestrator (and H3a7 safety-first designer/implementer).
- **OpenAI Codex:** Independent Gate 6 Reviewer for H3a7 (`prompts/CODEX-H3a7-REVIEW-PACKAGE.md` → `reviews/H3a7-R-codex.md`), and Implementation Engineer for subsequent approved milestones (`SEC-F15.2-A/B`, `M2`–`M9`).
- **Claude Code:** Mathematical Architect & Design Challenger (`prompts/CLAUDE-REVISION-3-DESIGN-PACKAGE.md` → `reviews/REV3-design-challenge-claude.md`).
- **Execution Mode:** `MODE_B = MANUAL_HANDOFF` (`.orchestration/compliance-mode-assessment.md`). No unverified automated external CLI spawning. No self-approval.

## Canonical Sequential Dependency Graph (`SHARED-DATA-MODEL.md §5`, Revision 3)

```
P0.1–P0.5 (PASSED) ── H1-H2 (PASSED, f24137a) ── H3a7 Conservative Safety Net (Codex Gate 6)
H3a7 ── SEC-F15.2-A (Narrow Streaming MAX_TEXT_CHARS + page.close() Hotfix)
     ├── SEC-F15.2-B (Deep PDF Resource-Bomb & Calibrated OS Worker RAM Cap — before M9)
     └── M2 / P2.a (b3-v2 Base, SDM-1 8-Invariant NodeRelation, Wire-Exact Serializer, κ Truth Table)
         ── M3-ALIGN (Single-Pass F-02 alpha_rec=0.25 + Approved F-19 + F-22 bound + F-03A/C + F-08 + F-10)
         ── M4 / P1 (Unified Document IR, line_index-gap paragraph_boundaries, Span-Only Capped table_grids)
         ── M5 / P3 (5-Class Two-Stage Adaptive Router + Wrap-Invariant PARAGRAPH_MOVE)
         ── M6 / P4 (Exact Pruning E1-E5 + Source-Verified Vectorization + Fenwick LIS)
         ── M7 / P5 (Unified-IDF Discriminative Recovery + Relation-Aware Net-Diff Re-Evaluation)
         ── M8 / P6 (Table Diff — STRICTLY GATED BEHIND M7! Span-Excluded Localized Budget)
         ── M9 / P7 (Fallback-Safe F-16 Anchor Diff, F-09, F-17/18/20/13, A-N7, Final §16 Report)
```
