You are the independent reviewer. Read-only: do not edit anything. Review the "review
safety net": app/engines/change_guard.py, tests/test_change_guard.py and the diff below.
Specifications: .orchestration/prompts/H3a-safety-net.md and H3a2-safety-net-gaps.md.
Business rule from the product owner: unexplained numeric or negation changes require human
review; date/duration changes require review; review_priority must NOT be raised; existing
test expectations may change only with that business basis.

Look for: changes in numbers or negation that still pass silently (give exact old/new text);
frequent false alarms in ordinary Vietnamese contract wording; crashes or schema violations
(needs_review == bool(warnings)); non-linear time; offsets wrong with NFD or astral text;
a test that was weakened. Verify claims by reading the code; if you cannot run something,
say so. Number findings, mark each BLOCKING or MINOR, and end with "approved" or
"changes required" before the completion marker.

Diff of existing files:
```diff
diff --git a/app/engines/compact_alignment.py b/app/engines/compact_alignment.py
index f0d2657..a0fc5e8 100644
--- a/app/engines/compact_alignment.py
+++ b/app/engines/compact_alignment.py
@@ -6,6 +6,7 @@ import re
 from app.core import config
 from app.engines.alignment_budget import AlignmentBudget, AlignmentBudgetError, AlignmentResultTooLargeError
 from app.engines.clause_aligner import ALIGNMENT_CONFIG, align_documents
+from app.engines.change_guard import unexplained_changes
 from app.engines.entity_delta import pair_entities
 from app.engines.entity_extractor import extract_entities
 from app.engines.legal_tokens import tokenize_legal_spans
@@ -158,6 +159,15 @@ def add_semantic_entities(records, old, new, budget):
                                        row["warnings"], deltas, row["old_entities"], row["new_entities"],
                                        parent_status=row.get("parent_status"))
         row.update(classification)
+        if old_node and new_node and row["category"] in ("MODIFIED", "MOVED_AND_MODIFIED"):
+            guard_codes = unexplained_changes(
+                old_node["own_text"], old_node["body_offset"],
+                [delta["old_entity"] for delta in deltas if delta.get("old_entity")],
+                new_node["own_text"], new_node["body_offset"],
+                [delta["new_entity"] for delta in deltas if delta.get("new_entity")])
+            row["warnings"] = sorted(set(row["warnings"]) | set(guard_codes))
+            row["review_reasons"] = sorted(set(row["review_reasons"]) | set(guard_codes))
+            row["needs_review"] = bool(row["warnings"])
         cross_refs = [entity for entity in row["old_entities"] + row["new_entities"]
                       if entity.get("signal_type") == "CROSS_REF"]
         if any(entity.get("evidence_scope") == "UNRESOLVED" for entity in cross_refs):
@@ -214,4 +224,4 @@ def build_result(old, new, *, alignment_config=None, budget=None):
     return {"old_document": a, "new_document": b, "alignments": records, "warnings": warnings,
             "needs_review": bool(warnings or a["needs_review"] or b["needs_review"]), "config": cfg,
             "b3_schema_version": "b3-v1", "entity_rules_version": "b3-rules-v1",
-            "priority_rules_version": "b3-priority-v1", "semantic_stage": semantic_stage}
+            "priority_rules_version": "b3-priority-v2", "semantic_stage": semantic_stage}
diff --git a/app/engines/review_priority.py b/app/engines/review_priority.py
index 311b11b..8cb0cc9 100644
--- a/app/engines/review_priority.py
+++ b/app/engines/review_priority.py
@@ -20,6 +20,7 @@ def classify_pair(category, node_type, parent_changed, warnings, deltas, old_ent
         elif delta["signal_type"] == "DATE_DURATION_CHANGE" and delta["is_value_changed"]:
             high = True
             reasons.append("DATE_OR_DURATION_CHANGE")
+            resulting_warnings.add("DATE_OR_DURATION_CHANGE")
         elif delta["signal_type"] == "CROSS_REF_CHANGE":
             high = True
             reasons.append("INTERNAL_CROSS_REFERENCE_RISK")
diff --git a/app/schemas/alignment.py b/app/schemas/alignment.py
index c854fee..cc27461 100644
--- a/app/schemas/alignment.py
+++ b/app/schemas/alignment.py
@@ -373,7 +373,7 @@ class StructuredComparisonResponse(CompactModel):
     needs_review: bool
     b3_schema_version: str = "b3-v1"
     entity_rules_version: str = "b3-rules-v1"
-    priority_rules_version: str = "b3-priority-v1"
+    priority_rules_version: str = "b3-priority-v2"
     semantic_stage: SemanticStage = Field(default_factory=SemanticStage)
 
     @model_validator(mode="after")
diff --git a/frontend/src/semanticStage.test.tsx b/frontend/src/semanticStage.test.tsx
index 4b88fae..f2c6933 100644
--- a/frontend/src/semanticStage.test.tsx
+++ b/frontend/src/semanticStage.test.tsx
@@ -5,6 +5,7 @@ import App from './App'
 import { compareText } from './api'
 import { AnalysisPanel } from './components/AnalysisPanel'
 import { buildHtmlReport } from './report'
+import { reasonLabel } from './semanticStage'
 import { makeResult } from './test/fixtures'
 import type { StructuredResult } from './types'
 
@@ -20,6 +21,13 @@ function partial(): StructuredResult {
 
 afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals() })
 
+it('labels safety net review reasons in Vietnamese', () => {
+  expect(reasonLabel('UNEXPLAINED_NUMBER_CHANGE')).toBe('Số liệu thay đổi chưa được giải thích')
+  expect(reasonLabel('UNEXPLAINED_NEGATION_CHANGE')).toBe('Từ phủ định thay đổi chưa được giải thích')
+  expect(reasonLabel('DATE_OR_DURATION_CHANGE')).toBe('Thay đổi ngày hoặc thời hạn')
+  expect(reasonLabel('UNKNOWN_REASON')).toBe('UNKNOWN_REASON')
+})
+
 describe('incomplete semantic analysis', () => {
   it('does not describe unassessed signals as no change or LOW', () => {
     const result = partial()
diff --git a/frontend/src/semanticStage.ts b/frontend/src/semanticStage.ts
index 14eb9ff..2f47b3c 100644
--- a/frontend/src/semanticStage.ts
+++ b/frontend/src/semanticStage.ts
@@ -11,5 +11,11 @@ export function priorityLabel(priority: ReviewPriority): string {
 }
 
 export function reasonLabel(reason: string): string {
-  return reason === 'SEMANTIC_ANALYSIS_INCOMPLETE' ? 'Phân tích tín hiệu chưa hoàn tất' : reason
+  switch (reason) {
+    case 'SEMANTIC_ANALYSIS_INCOMPLETE': return 'Phân tích tín hiệu chưa hoàn tất'
+    case 'UNEXPLAINED_NUMBER_CHANGE': return 'Số liệu thay đổi chưa được giải thích'
+    case 'UNEXPLAINED_NEGATION_CHANGE': return 'Từ phủ định thay đổi chưa được giải thích'
+    case 'DATE_OR_DURATION_CHANGE': return 'Thay đổi ngày hoặc thời hạn'
+    default: return reason
+  }
 }
diff --git a/tests/test_review_priority.py b/tests/test_review_priority.py
index 95771d8..0016f97 100644
--- a/tests/test_review_priority.py
+++ b/tests/test_review_priority.py
@@ -19,11 +19,12 @@ def test_material_money_change_is_critical_and_requires_review():
     assert "CRITICAL_PRIORITY_CHANGE" in result["warnings"]
 
 
-def test_high_date_change_does_not_automatically_require_review():
+def test_high_date_change_requires_review():
     old, new, deltas = delta("30 ngày", "45 ngày")
     result = classify_pair("MODIFIED", "CLAUSE", False, [], deltas, old, new)
     assert result["review_priority"] == "HIGH"
-    assert result["needs_review"] is False
+    assert result["needs_review"] is True
+    assert "DATE_OR_DURATION_CHANGE" in result["warnings"]
 
 
 def test_table_is_manual_review_and_formatting_only_is_low():
```
