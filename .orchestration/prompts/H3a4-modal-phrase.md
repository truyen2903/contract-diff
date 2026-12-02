Finish prompts/H3a3-redesign.md. The current worktree already holds your opcode-based
implementation with 2 failing tests; the architect's specification was missing this rule.
Obey .orchestration/architecture.md. Edit only app/engines/change_guard.py and
tests/test_change_guard.py. Do not commit or stage. Do not weaken the 2 failing tests.

A negation PHRASE is the negation token plus a following modal tail when one of these
follows it (longest match): được, phải, cần, cần phải, có quyền, có nghĩa vụ, được phép,
được quyền, chịu trách nhiệm, bắt buộc. With no modal tail, the phrase is (negation,
following word token) as before. The negation list of an opcode holds every phrase of which
ANY token lies inside the opcode span; compare old and new lists per opcode. So
"không có quyền" -> "không có nghĩa vụ" and "không được" -> "không cần phải" flag, while
"không được bán" -> "không được thuê", "đơn giá không bao gồm" -> "phí dịch vụ không bao
gồm" and "không tiết lộ" -> "không chia sẻ" stay quiet.

Run the full suite with C:/Users/Admin/contract-diff/.venv/Scripts/python.exe -m pytest -q
-p no:cacheprovider and PYTEST_DEBUG_TEMPROOT set to a new directory outside the repository;
report real output.
