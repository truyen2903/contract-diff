# Codex Task Package — M2 (`P2.a`, Revision 4): Multi-Dimensional Change Evidence, Shared `b3-v2` Contract & Cross-Reference Fixes

- **Specs (read verbatim):** `.orchestration/specs/SHARED-DATA-MODEL.md` (Rev 4, `7e3308682434`) + `.orchestration/specs/M2-P2a-spec.md` (Rev 4, `e25406e79bf5`)
- **Precondition:** `H3a8` & `SEC-F15.2-A` committed after Gate 6 `APPROVED`, AND Claude Revision 4 Design Review (`reviews/REV4-delta-challenge-claude.md`) `APPROVED` for `SHARED-DATA-MODEL` & `M2`.
- **Workspace:** `C:\Users\Admin\contract-diff-aedd` (`aedd/integration`). Never touch `C:\Users\Admin\contract-diff` or `output/`.
- **Allowed Write Scope:** `app/api/routes/structured.py`, `app/engines/{similarity,clause_aligner,compact_alignment,entity_extractor,entity_delta,text_diff}.py`, `app/schemas/alignment.py`, `tests/test_change_evidence.py`, `tests/fixtures/`, `frontend/src/{evidence.ts,evidence.test.ts,types.ts,api.ts,components/DiffPane.tsx,report.ts,report.test.ts,semanticStage.ts,index.css}`.

## Key Requirements (Revision 4)
1. **Single $\kappa(\ell)$ Contract & Contradiction-Free Truth Table (`M2-1`, `M2-2`, `SDM-3`):** Implement `canonical_label_key` and `extract_number_span`; enforce `label_change is None` whenever $\kappa$ are equal; enforce the complete 7-row Rev 4 §1.3 truth table (`UNCHANGED` + `LABEL_CHANGED` + `LabelChange(ADDED|DELETED)` for one-sided `None` $\kappa$; `ADDED`/`DELETED` legally carrying `SPLIT`/`MERGED`/`RESTRUCTURED` matching `row.relation_ids`).
2. **Polarity-Safe `FORMAT_CHANGED` (`M2-3`):** NEVER strip `()` or polarity signs adjacent to digits; NEVER emit body `FORMAT_CHANGED` if `change_guard` fires or `semantic_stage.status == "INCOMPLETE_BUDGET"`.
3. **Frozen Core `b3-v2` + Wire-Exact Serializer + All Shared Types (`SDM-1..4`, `R3-X1`, `N-SDM-1`):** Declare all canonical shared types from `SHARED-DATA-MODEL.md` Rev 4 §1.1; enforce all 8 `SDM-1` relation invariants; preserve `b3-v1` compat and freeze an M2 `b3-v2` fixture; validate dict inputs inside `serialize_structured_response()` so `check_compact_size` and FastAPI routes (`structured.py`) emit 100% byte-identical wire payloads.
4. **Cross-Reference Fixes (`F-07.1..5`) & Single-Source `frontend/src/evidence.ts`:** Zero-length `'anchor'` segments in `DiffPane.tsx` & `report.ts` (`escapeHtml` + CSP intact).
5. **Mandatory Verification:** All tests in `M2-P2a-spec.md §6`, **`tests/test_safety_invariants.py`**, `4/4 LABEL` dev cases `1/1`, `14/14` compat, full backend+frontend suites, harness. Do NOT commit or push.
