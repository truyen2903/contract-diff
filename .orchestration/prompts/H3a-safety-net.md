Implement a "review safety net". Obey .orchestration/architecture.md. Test first. Do not
commit or stage. Never run pytest with a temp root inside this repository (set
PYTEST_DEBUG_TEMPROOT to a new directory outside it, and pass -p no:cacheprovider).
Python: C:/Users/Admin/contract-diff/.venv/Scripts/python.exe

## Business rule (decided by the product owner)
1. When numeric content or negation words differ between the two sides of a PAIRED row and
   no entity delta explains the difference, the row requires human review.
2. A changed, added or deleted date/duration value requires human review.
3. Flagging must NOT raise review_priority. Not every change is a severe risk.

## Design
New pure module app/engines/change_guard.py, linear time, no new dependency.
Input per side: own_text, body_offset, that row's entities that take part in any entity delta
(including FORMATTING_ONLY). Blank those entities' [char_start, char_end) spans in own_text
(skip evidence_scope INHERITED); for a MONEY delta entity with money_spelled_raw also blank
that spelled text where it follows the entity. Then take own_text[body_offset:], NFC
normalise, casefold, and build two ORDERED sequences per side:
- numbers: every digit run with inner "." or "," (\d+(?:[.,]\d+)*), plus Vietnamese number
  words (không excluded here; một mốt hai ba bốn tư năm lăm sáu bảy tám chín mười mươi chục
  linh lẻ trăm nghìn ngàn vạn triệu tỷ tỉ rưỡi). A number-word run counts only if it has two
  or more number words in a row, or is directly followed by a unit word (ngày tháng năm tuần
  giờ phút đồng lần bản phần quý đợt kỳ). This keeps "đầu tư", "tỷ lệ", "triệu tập" quiet.
- negations: không chưa chẳng chả đừng chớ cấm miễn.
Compare sequences of the whole body (not the word diff), so swapped values are noticed.
Apply only to rows with both an old and a new node and category MODIFIED or
MOVED_AND_MODIFIED. Difference in numbers -> UNEXPLAINED_NUMBER_CHANGE; in negations ->
UNEXPLAINED_NEGATION_CHANGE.

## Wiring
- app/engines/compact_alignment.py add_semantic_entities: add each code to row warnings and
  review_reasons, set needs_review True, leave review_priority and semantic_signals as they
  are. Keep the invariant needs_review == bool(warnings).
- app/engines/review_priority.py: DATE_OR_DURATION_CHANGE must also be a warning (so
  needs_review is True). Priority unchanged.
- priority_rules_version becomes "b3-priority-v2" (compact_alignment.py and the schema default).
- frontend/src/semanticStage.ts reasonLabel: Vietnamese labels for the three codes, e.g.
  "Số liệu thay đổi chưa được giải thích", "Từ phủ định thay đổi chưa được giải thích",
  "Thay đổi ngày hoặc thời hạn". Add a test in a frontend test file (you cannot run npm; the
  architect will).

## Tests (new file tests/test_change_guard.py)
End to end through app.core.jobs.compare_structured_texts on invented text. Positive:
"cam kết" -> "không cam kết"; negation removed; a month/year written "tháng 3/2026" ->
"tháng 4/2026" if no date delta covers it; a long spelled amount whose words change; two
non-entity numbers swapped; NFD-encoded Vietnamese negation. Negative (must NOT add the
codes): plain wording change; inserting "tư vấn", "đầu tư", "tỷ lệ"; renumbering only;
a money change fully explained by its delta; formatting-only money change; ADDED and
DELETED rows. Assert review_priority is identical with and without the guard for a flagged
row, and that a 30 -> 90 ngày change is HIGH with needs_review True.

## Existing tests
An existing expectation may be changed ONLY where it contradicts business rule 2 (e.g.
tests/test_review_priority.py "high date change does not automatically require review").
Any other failing existing test means your implementation is wrong or the rule is unclear:
leave the test alone and report it. In your final answer list every existing expectation you
changed, old and new value, and which rule justifies it; report the real pytest output.
