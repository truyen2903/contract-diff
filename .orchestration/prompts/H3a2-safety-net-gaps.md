Follow-up to H3a (prompts/H3a-safety-net.md). Obey .orchestration/architecture.md. Failing
test first, end to end through app.core.jobs.compare_structured_texts. Do not commit or
stage. Edit only app/engines/change_guard.py and tests/test_change_guard.py. Priority and
semantic_signals must stay untouched; keep the guard linear. These are gaps in the
architect's specification:

G1. Moving a negation is invisible: "A không được bán, B được thuê" -> "A được bán, B
    không được thuê" and the same with one subject, "A không được bán, A được thuê" ->
    "A được bán, A không được thuê", raise nothing. Compare the ordered list of negation
    SIGNATURES: (previous word token, negation, next two word tokens), word tokens being the
    guard's own tokens so punctuation changes do not matter. Entities explained by a delta
    stay blanked.
G2. A lone number word is dropped unless a listed unit follows ("hai liên" -> "bốn liên",
    "một nửa" -> "toàn bộ"). These words always count, alone or not: hai ba bốn sáu bảy tám
    chín mười mươi mốt lăm rưỡi nửa. The others (một tư năm chục linh lẻ trăm nghìn ngàn
    vạn triệu tỷ tỉ) keep the run-or-unit rule, so "đầu tư", "tỷ lệ", "triệu tập",
    "một thông báo" stay quiet.

Tests must also show these stay quiet: punctuation-only change next to a negation
("không giao, nhận" -> "không giao; nhận"); a wording change far from an unchanged negation;
"gửi một thông báo" -> "gửi thông báo".
Run the full backend suite with -p no:cacheprovider and PYTEST_DEBUG_TEMPROOT outside the
repository (C:/Users/Admin/contract-diff/.venv/Scripts/python.exe) and report real output.
