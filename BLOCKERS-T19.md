# T19 review blocker

## F2 document-wide entity budget

The reviewer’s `pp.py` changes every clause at both document sizes. Each old and new clause has five entities recognized by `71e7137` and three additional entities on the current branch. The additional entities are the named reference to Mục 3 and the two currency-prefixed amounts. There are no spelled parentheticals or entities on unchanged rows in this repro.

| Clauses | Pre-T15 entities and status | Entities required on this branch | Status at 512 |
| --- | --- | --- | --- |
| 34 | 340 · COMPLETE | 544 | INCOMPLETE_BUDGET · 34 changed rows UNASSESSED |
| 40 | 400 · COMPLETE | 640 | INCOMPLETE_BUDGET · 40 changed rows UNASSESSED |

The required totals were measured in a diagnostic process with an instance-only budget override. The production limit remains 512 with one charge per emitted entity. The requested regression coverage, including `test_invariant_s3_incomplete_budget_never_claims_complete_or_low` and `test_truth_table_incomplete_budget_forbids_format_changed`, preserves the stage-wide fallback on exhaustion. Making both documents complete would require omitting entities from changed clauses or changing the budget or fallback semantics.

The implementation reduces consumption where possible by excluding new classes from distant unchanged nodes, retaining references to renumbered targets, and storing attached spelled text on the numeric money entity.
