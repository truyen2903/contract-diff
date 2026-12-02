# Implementation Task Package — P5-RECOVERY (M7, Revision 5): Evidence-Validated Relationship Recovery & Strict Verbatim S8

- **Spec (read verbatim):** `.orchestration/specs/M7-Phase5-relationship-recovery-spec.md` (LOCKED APPROVED Rev 5, `cc72d4ecb1ff` + mandatory condition **`I-M7-1`**)
- **Shared Contract:** `.orchestration/specs/SHARED-DATA-MODEL.md` (LOCKED Rev 4, `7e3308682434`)
- **Precondition:** `M6` (`P4-PRUNING`) committed & Gate 6 `APPROVED`. (`M7` design APPROVED & LOCKED in `reviews/REV5-micro-delta-claude.md` with mandatory condition **`I-M7-1`** and notes `N5-2`, `N5-3`.) Strictly prerequisite BEFORE `M8`!
- **Workspace:** `C:\Users\Admin\contract-diff-aedd` (`aedd/integration`). Never touch `C:\Users\Admin\contract-diff` or `output/`.
- **Allowed Write Scope:** `app/core/config.py`, `app/engines/{alignment_budget,relationship_recovery,clause_aligner,diff_router,compact_alignment}.py`, `app/schemas/alignment.py`, `tests/test_relationship_recovery.py`.

## Key Requirements (LOCKED Rev 5 + Mandatory Condition `I-M7-1` + Notes `N5-2`, `N5-3`)
1. **Unified Stage 3 TF-IDF Corpus & Bounded Candidate Gen (`M7-3`):** Single `fit_lexical_with_idf` across both docs; inverted-index candidate gen for 1:1/cross-type; local anchored windows ($k \le 4$) for split/merge/M:N; explicit `s_nbr = 0.0` when anchor sets empty; `MAX_RECOVERY_WORK = 500_000`.
2. **Closed-Form $S(L, R)$ & Common-Run Residue Gate (`M7-1`, `R4-M7-2`):** Exact two-branch $S(L, R)$ (`0.50/0.25/0.10/0.08/0.07` or `0.45/0.20/0.12/0.09/0.07/0.07`), longest contiguous common word run residue cosine `< 0.25` rejection, deterministic set packing.
3. **S8 Risk Preservation, Strict Verbatim-Only Rule 5 & Mandatory Condition `I-M7-1` (`SDM-3`, `M7-2`, `N-M7-1`, `R4-M7-1`, `N5-2`, `N5-3`):**
   - `DELETED`/`ADDED` members legally carry `"SPLIT"`/`"MERGED"`/`"RESTRUCTURED"` matching `relation_ids`; `cross_type_match` sets `parent_status = None` (`N4-2`).
   - Compute `P_base(L, R)` via exact production unpaired `pair_entities` + `classify_pair`!
   - Rule 5 (`review_priority = "MEDIUM"`, `evidence_basis = "VERBATIM_POSITIONAL_SPLIT_MATCH"`, `needs_review = True`) applies **IFF** EVERY non-verbatim residual opcode consists **EXCLUSIVELY** of structural label/numbering prefixes, whitespace, and an explicit closed sentence-punctuation set (e.g., `. , ; :` — NEVER `%` or `-`, per **`N5-2`**!) with ZERO added/deleted/replaced lexical words AND strict 1-to-1 positional entity bijection holds AND H3a8 guard is empty! Any lexical edit (including `"trừ lỗi bên thuê"` / `"trừ trường hợp bất khả kháng"`) enforces `max(P_sem, P_base)` + `needs_review = True`!
   - **MANDATORY CONDITION `I-M7-1` (Member Rows Must Obey the Same Floor as the Relation — Copied Verbatim from `reviews/REV5-micro-delta-claude.md` §4):**
     1. Apply §3 step 3 entity reclassification on member rows **ONLY** when **EVERY** step 5 condition holds for the relation (strict 1-to-1 verbatim spans AND zero net polarity/scope/number/lexical edit in the surrounding clause).
     2. Otherwise, member rows MUST keep their own `entity_deltas`, `review_priority`, and `warnings`, NEVER lower than before recovery!
     3. **Required test (`I-M7-1`):** old `"Bên B bồi thường … kho lạnh trung tâm. Phí bồi thường tối đa là 5 triệu đồng."`, split so part 1 gains `"trừ lỗi bên thuê"` and the money sentence becomes part 2 → **BOTH member rows stay `CRITICAL`** (base row MUST NOT fall to `MEDIUM`!).
   - **Note `N5-3` (Schema Enum Preservation):** `SPLIT_MOVED_UNCHANGED` is NOT a `pairing_status` enum value (`PAIRED | ADDED | DELETED | AMBIGUOUS` stays unchanged); implement verbatim entity suppression as omission of the redundant delta plus `evidence_basis = "VERBATIM_POSITIONAL_SPLIT_MATCH"` without widening the enum!
4. **Verification:** All 3 restructuring schema validations (`SDM-3`), **`I-M7-1` moved-money + exception-split member-row test**, Claude's exception-added split tests (`R4-M7-1`), shared-preamble/suffix S8 tests (`R4-M7-2`), `dev_split`/`dev_merge` `1/1`, all 8 `SDM-1` negative tests, `tests/test_safety_invariants.py`, full pytest, `14/14` compat, harness. Do NOT commit or push without Gate 6.
