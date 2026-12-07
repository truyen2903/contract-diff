import pytest

from app.core.jobs import compare_structured_texts
from app.schemas.alignment import StructuredComparisonResponse


def compare(old, new):
    return StructuredComparisonResponse.model_validate(compare_structured_texts(old, new))


def paired_row(result, old_text):
    node = next(node for node in result.old_document.nodes if node.own_text == old_text)
    row = next(row for row in result.alignments if row.old_node_id == node.node_id)
    assert row.new_node_id is not None
    return row


def assert_high(row, reason):
    assert row.review_priority in {"HIGH", "CRITICAL"}
    assert row.needs_review
    assert reason in row.review_reasons
    assert reason in row.warnings


@pytest.mark.parametrize("replacement", ["", "Điều 2. Thiết bị dự phòng\n"])
def test_renumbered_target_is_reviewed_for_stale_or_retargeted_reference(replacement):
    target = "Điều 2. Bàn giao"
    source = "1. Biên bản được lập theo Điều 2."
    before = f"Điều 1. Quy định chung\n{source}\n{target}"
    after = f"Điều 1. Quy định chung\n{source}\n{replacement}Điều 3. Bàn giao"
    result = compare(before, after)
    row = paired_row(result, target)
    assert row.category == "RENUMBERED"
    assert_high(row, "STRUCTURAL_REFERENCE_TARGET_CHANGED")
    assert_high(paired_row(result, source), "STRUCTURAL_REFERENCE_TARGET_CHANGED")


def test_moved_clause_outgoing_reference_is_retargeted():
    source = "1. Biên bản được lập theo Điều 2."
    before = f"Điều 1. Quy định chung\n{source}\nĐiều 2. Bàn giao\nĐiều 3. Hồ sơ"
    after = f"Điều 1. Quy định chung\nĐiều 2. Hồ sơ\n{source}\nĐiều 3. Bàn giao"
    result = compare(before, after)
    row = paired_row(result, source)
    assert row.category in {"MOVED", "MOVED_AND_MODIFIED"}
    assert_high(row, "STRUCTURAL_REFERENCE_TARGET_CHANGED")


def test_clause_moved_under_exception_changes_scope():
    clause = "1. Bên thuê hoàn trả thiết bị tại kho trung tâm."
    before = f"Điều 1. Bàn giao\n{clause}\nĐiều 2. Ngoại lệ"
    after = f"Điều 1. Bàn giao\nĐiều 2. Ngoại lệ\n{clause}"
    row = paired_row(compare(before, after), clause)
    assert row.category == "MOVED"
    assert_high(row, "STRUCTURAL_SCOPE_CHANGED")


def test_article_moved_between_sections_changes_scope():
    article = "Điều 2. Kiểm tra"
    regular = "Chương I: Quy định chung"
    conditions = "Chương II: Điều kiện"
    before = f"{regular}\n{article}\n{conditions}\nĐiều 3. Hồ sơ"
    after = f"{regular}\n{conditions}\n{article}\nĐiều 3. Hồ sơ"
    assert_high(paired_row(compare(before, after), article), "STRUCTURAL_SCOPE_CHANGED")


def test_precedence_order_reversal_is_reviewed():
    first = "1. Trước tiên, bên vận hành phải khóa van."
    second = "2. Sau đó, bên vận hành phải ngắt nguồn điện."
    prefix = "Điều 1. Quy trình\n"
    result = compare(prefix + first + "\n" + second, prefix + second + "\n" + first)
    moved = [row for row in result.alignments if row.category == "MOVED"]
    assert moved
    for row in moved:
        assert_high(row, "STRUCTURAL_OPERATIVE_ORDER_CHANGED")


def test_standalone_dispute_locator_renumber_is_reviewed():
    heading = "Điều 2. Giải quyết tranh chấp"
    before = f"Điều 1. Giao nhận\n{heading}\n1. Tòa án tại tỉnh An Bình giải quyết vụ kiện."
    after = before.replace("Điều 2.", "Điều 8.")
    row = paired_row(compare(before, after), heading)
    assert row.category == "RENUMBERED"
    assert_high(row, "SENSITIVE_PROVISION_RENUMBERED")


def test_consistent_renumber_after_insertion_stays_low():
    heading = "Điều 2. Giải quyết tranh chấp"
    source = "1. Khiếu nại được chuyển tiếp theo Điều 2."
    before = f"Điều 1. Thông báo\n{source}\n{heading}"
    after = ("Điều 1. Thông báo\n" + source.replace("Điều 2", "Điều 3")
             + "\nĐiều 2. Biểu mẫu\nĐiều 3. Giải quyết tranh chấp")
    result = compare(before, after)
    assert paired_row(result, heading).category == "RENUMBERED"
    for text in (heading, source):
        row = paired_row(result, text)
        assert row.review_priority == "LOW"
        assert not row.needs_review


def test_unreferenced_appendix_swap_does_not_raise_review():
    first = "Phụ lục 1: Sơ đồ kho\nHình minh họa lối vào."
    second = "Phụ lục 2: Mẫu nhãn\nHình minh họa thùng gỗ."
    prefix = "Điều 1. Hồ sơ\n"
    result = compare(prefix + first + "\n" + second, prefix + second + "\n" + first)
    assert not result.needs_review
    assert all(row.review_priority == "LOW" for row in result.alignments)


def test_consistent_citations_with_overlapping_old_and_new_labels_stay_low():
    source = "1. Vật tư theo Điều 2, bản vẽ theo Điều 3."
    before = f"Điều 1. Hồ sơ\n{source}\nĐiều 2. Vật tư\nĐiều 3. Bản vẽ"
    after = ("Điều 1. Hồ sơ\n1. Vật tư theo Điều 3, bản vẽ theo Điều 4."
             "\nĐiều 2. Biểu mẫu\nĐiều 3. Vật tư\nĐiều 4. Bản vẽ")
    result = compare(before, after)
    for text in (source, "Điều 2. Vật tư", "Điều 3. Bản vẽ"):
        row = paired_row(result, text)
        assert row.review_priority == "LOW"
        assert not row.needs_review


@pytest.mark.parametrize(("citation", "updated", "old_target", "new_target"), [
    ("khoản 1 Điều 3 và Điều 2", "khoản 1 Điều 4 và Điều 3",
     "Điều 2. Giao nhận\n1. Bên bán giao hàng tại kho.\nĐiều 3. Giải quyết tranh chấp\n"
     "1. Tranh chấp do Trọng tài giải quyết.",
     "Điều 3. Giao nhận\n1. Bên bán giao hàng tại kho.\nĐiều 4. Giải quyết tranh chấp\n"
     "1. Tranh chấp do Trọng tài giải quyết."),
    ("Điều 2.1", "Điều 3.1", "Điều 2. Giao nhận\n2.1. Bên bán giao hàng tại kho.",
     "Điều 3. Giao nhận\n3.1. Bên bán giao hàng tại kho."),
], ids=["standard", "dotted"])
def test_inserted_article_with_consistent_citations(citation, updated, old_target, new_target):
    source = f"1.1. Nội dung thực hiện theo {citation}."
    prefix = "Điều 1. Phạm vi\n"
    inserted = "Điều 2. Bảo mật\n2.1. Các bên giữ bí mật.\n"
    result = compare(prefix + source + "\n" + old_target,
                     prefix + source.replace(citation, updated) + "\n" + inserted + new_target)
    assert paired_row(result, source).category == "MODIFIED"
    assert [row.category for row in result.alignments if row.needs_review] == ["ADDED"]


def test_consistent_overlapping_citations_keep_the_duration_change():
    source = "1. Vật tư giao trong 10 ngày theo Điều 2, bản vẽ theo Điều 3."
    before = f"Điều 1. Hồ sơ\n{source}\nĐiều 2. Vật tư\nĐiều 3. Bản vẽ"
    after = ("Điều 1. Hồ sơ\n1. Vật tư giao trong 15 ngày theo Điều 3, bản vẽ theo Điều 4.\n"
             "Điều 2. Biểu mẫu\nĐiều 3. Vật tư\nĐiều 4. Bản vẽ")
    result = compare(before, after)
    row = paired_row(result, source)
    assert_high(row, "DATE_OR_DURATION_CHANGE")
    assert row.review_reasons == ["DATE_OR_DURATION_CHANGE"]
    assert "CONTENT_MODIFIED" in row.change_types
    for heading in ("Điều 2. Vật tư", "Điều 3. Bản vẽ"):
        target = paired_row(result, heading)
        assert target.category == "RENUMBERED"
        assert target.review_priority == "LOW"
        assert not target.needs_review


@pytest.mark.parametrize("renumber", [False, True])
def test_unreferenced_appendix_paragraph_swap(renumber):
    prefix = "Điều 1. Hồ sơ\n1. Hợp đồng có hai phụ lục đính kèm.\n"
    first = "Sơ đồ kho\nHình minh họa lối vào kho trung tâm."
    second = "Mẫu nhãn hàng\nHình minh họa nhãn thùng gỗ."
    result = compare(prefix + f"Phụ lục 1: {first}\nPhụ lục 2: {second}",
                     prefix + f"Phụ lục {1 if renumber else 2}: {second}\n"
                     f"Phụ lục {2 if renumber else 1}: {first}")
    assert not result.needs_review
    assert all(row.review_priority == "LOW" for row in result.alignments)


@pytest.mark.parametrize("lettered", [False, True])
def test_unreferenced_appendix_swap_with_moved_articles(lettered):
    if lettered:
        prefix = ""
        first = ("Phụ lục A\n\nĐiều 1. Quy trình bảo quản\n"
                 "1. Bên nhận phải duy trì nhiệt độ kho ổn định.\nĐiều 2. Kiểm định định kỳ\n"
                 "1. Bên nhận phải ghi nhật ký kho hàng ngày.\n")
        second = ("Phụ lục B\n\nĐiều 1. Quy trình đóng gói\n"
                  "1. Bên giao phải niêm phong thùng hàng.\nĐiều 2. Vận chuyển nội bộ\n"
                  "1. Bên giao phải bàn giao phiếu xuất kho.\n")
        suffix = "\nPhụ lục C\n\nĐiều 1. Hồ sơ đính kèm\n1. Biên bản bàn giao theo mẫu."
    else:
        prefix = "Điều 1. Hồ sơ\n"
        first = ("Phụ lục 1: Quy trình bảo quản\nĐiều 2. Bảo quản kho\n"
                 "1. Bên nhận phải duy trì nhiệt độ kho ổn định.\n")
        second = ("Phụ lục 2: Quy trình đóng gói\nĐiều 3. Đóng gói kiện hàng\n"
                  "1. Bên giao phải niêm phong thùng hàng.\n")
        suffix = ""
    result = compare(prefix + first + "\n" + second + suffix, prefix + second + "\n" + first + suffix)
    moved = [row for row in result.alignments if row.node_type == "ARTICLE" and row.category == "MOVED"]
    assert moved
    assert "STRUCTURAL_OPERATIVE_ORDER_CHANGED" not in result.warnings
    assert all(row.review_priority == "MEDIUM" and not row.needs_review for row in moved)


@pytest.mark.parametrize(("intro", "first", "second"), [
    ("Định nghĩa", '"Thiết bị" là máy chủ lưu trữ dữ liệu trung tâm.',
     '"Tài liệu" là sổ tay hướng dẫn vận hành hệ thống.'),
    ("Định nghĩa", '"Ngày thanh toán" là ngày bên mua chuyển khoản cho bên bán.',
     '"Biên bản nghiệm thu" là văn bản xác nhận hoàn thành bàn giao.'),
    ("Giải thích từ ngữ\nTrong hợp đồng này, các thuật ngữ dưới đây phải được hiểu như sau:",
     '"Thiết bị" là máy chủ lưu trữ dữ liệu trung tâm.',
     '"Tài liệu" là sổ tay hướng dẫn cài đặt phần mềm.'),
    ("Quy định chung\nCác thuật ngữ dưới đây phải được hiểu như sau:",
     '"Thiết bị" là máy chủ lưu trữ dữ liệu trung tâm.',
     '"Tài liệu" là sổ tay hướng dẫn cài đặt phần mềm.'),
    ("Danh mục", '"Ngày thanh toán" là ngày bên mua chuyển khoản cho bên bán.',
     '"Biên bản nghiệm thu" là văn bản xác nhận hoàn thành bàn giao.'),
], ids=["neutral", "legal-terms", "glossary-intro", "inherited-only", "incidental-nouns"])
def test_reordered_glossary_entries_stay_low(intro, first, second):
    result = compare(f"Điều 1. {intro}\n1. {first}\n2. {second}",
                     f"Điều 1. {intro}\n1. {second}\n2. {first}")
    assert any(row.category == "MOVED" for row in result.alignments)
    assert "STRUCTURAL_OPERATIVE_ORDER_CHANGED" not in result.warnings
    assert not result.needs_review
    assert all(row.review_priority in {"LOW", "MEDIUM"} for row in result.alignments)


def test_reordered_payment_milestones_require_order_review():
    prefix = "Điều 3. Thanh toán\n"
    first = "Đợt một: Bên mua phải thanh toán 30% giá trị hợp đồng khi ký kết."
    second = "Đợt hai: Bên mua phải thanh toán 70% giá trị hợp đồng sau khi nghiệm thu."
    result = compare(prefix + f"1. {first}\n2. {second}", prefix + f"1. {second}\n2. {first}")
    for clause in (f"1. {first}", f"2. {second}"):
        assert_high(paired_row(result, clause), "STRUCTURAL_OPERATIVE_ORDER_CHANGED")


def test_clause_moved_from_warranty_into_exception_article():
    warranty = "Điều 1. Nghĩa vụ bảo hành\n1. Bên bán sửa chữa miễn phí mọi hư hỏng phần cứng.\n"
    exception = "Điều 2. Ngoại lệ miễn trừ\n1. Thiên tai hoặc hỏa hoạn ngoài tầm kiểm soát."
    moved = "2. Bên bán cung cấp linh kiện thay thế chính hãng."
    result = compare(warranty + moved + "\n" + exception, warranty + exception + "\n" + moved)
    row = paired_row(result, moved)
    assert row.category == "MOVED"
    assert_high(row, "STRUCTURAL_SCOPE_CHANGED")


def test_in_place_section_heading_edit_does_not_raise_descendant_review():
    body = "Điều 1. Giao hàng\n1. Bên bán giao đúng tiến độ.\nĐiều 2. Kiểm tra\n1. Bên mua kiểm tra tại kho."
    result = compare("Chương I: Nghĩa vụ các bên\n" + body, "Chương I: Quyền và nghĩa vụ các bên\n" + body)
    assert [row.node_type for row in result.alignments if row.needs_review] == ["PARAGRAPH"]
    for provision in body.splitlines():
        row = paired_row(result, provision)
        assert row.category == "UNCHANGED"
        assert row.review_priority == "LOW"
        assert "STRUCTURAL_SCOPE_CHANGED" not in row.review_reasons


@pytest.mark.parametrize(("citation", "old_tail", "new_tail", "deleted", "replacement"), [
    ("Điều 2", "Điều 2. Bảo hành thiết bị\n1. Thời hạn bảo hành là 12 tháng.\n"
     "Điều 3. Phạt vi phạm\n1. Mức phạt tối đa là 8%.",
     "Điều 2. Phạt vi phạm\n1. Mức phạt tối đa là 8%.", "Điều 2. Bảo hành thiết bị", "Điều 3. Phạt vi phạm"),
    ("Điều 3", "Điều 2. Giao nhận\n1. Giao hàng tại kho bên mua.\n"
     "Điều 3. Bảo hành thiết bị\n1. Thời hạn bảo hành là 12 tháng.",
     "Điều 2. Giao nhận\n1. Giao hàng tại kho bên mua.", "Điều 3. Bảo hành thiết bị", None),
    ("khoản 2 Điều 2", "Điều 2. Bảo hành thiết bị\n1. Bảo hành tại trung tâm dịch vụ.\n"
     "2. Đổi mới miễn phí trong 30 ngày đầu.\nĐiều 3. Hồ sơ\n1. Bàn giao biên bản.",
     "Điều 2. Bảo hành thiết bị\n1. Bảo hành tại trung tâm dịch vụ.\nĐiều 3. Bảo mật\n"
     "1. Giữ bí mật thông tin.\nĐiều 4. Hồ sơ\n1. Bàn giao biên bản.",
     "2. Đổi mới miễn phí trong 30 ngày đầu.", None),
    ("Điều 2.1", "Điều 2. Bảo hành thiết bị\n2.1. Đổi mới miễn phí trong 30 ngày đầu.",
     "Điều 2. Bảo hành thiết bị", "2.1. Đổi mới miễn phí trong 30 ngày đầu.", None),
], ids=["gap-closed", "terminal-article", "clause-with-other-renumber", "dotted-clause"])
def test_unchanged_citation_to_deleted_provision_is_reviewed(citation, old_tail, new_tail, deleted, replacement):
    source = f"1. Bảo hành thực hiện theo {citation}."
    prefix = f"Điều 1. Quy định chung\n{source}\n"
    result = compare(prefix + old_tail, prefix + new_tail)
    target_id = next(node.node_id for node in result.old_document.nodes if node.own_text == deleted)
    assert next(row for row in result.alignments if row.old_node_id == target_id).category == "DELETED"
    source_row = paired_row(result, source)
    assert source_row.category == "UNCHANGED"
    assert_high(source_row, "STRUCTURAL_REFERENCE_TARGET_CHANGED")
    if replacement:
        assert_high(paired_row(result, replacement), "STRUCTURAL_REFERENCE_TARGET_CHANGED")


@pytest.mark.parametrize(("title", "clause"), [
    ("Giới hạn trách nhiệm", ""),
    ("Bồi thường thiệt hại", ""),
    ("Phạt vi phạm", ""),
    ("Bảo mật thông tin", ""),
    ("Điều khoản chung", "\n1. Tranh chấp do Trọng tài giải quyết."),
    ("Điều khoản chung", "\nCác bên giải quyết tranh chấp tại Tòa án."),
    ("Giải quyết tranh chấp", ""),
])
def test_sensitive_locator_renumber_is_reviewed_even_with_updated_citation(title, clause):
    heading = f"Điều 2. {title}"
    source = "1. Hồ sơ thực hiện theo Điều 2."
    before = f"Điều 1. Hồ sơ\n{source}\n{heading}{clause}"
    result = compare(before, before.replace("Điều 2", "Điều 8"))
    article = next(node for node in result.old_document.nodes if node.number_label == "Điều 2")
    row = paired_row(result, article.own_text)
    assert row.category == "RENUMBERED"
    assert_high(row, "SENSITIVE_PROVISION_RENUMBERED")
    assert not paired_row(result, source).needs_review


def test_structural_review_is_deterministic():
    before = ("Điều 1. Quy định\n1. Thực hiện theo Điều 2 và Điều 3.\n"
              "Điều 2. Thanh toán\n1. Bên mua phải trả phí.\n"
              "Điều 3. Nghiệm thu\n1. Bên bán phải bàn giao.")
    after = ("Điều 1. Quy định\n1. Thực hiện theo Điều 2 và Điều 4.\n"
             "Điều 2. Nghiệm thu\n1. Bên bán phải bàn giao.\n"
             "Điều 4. Thanh toán\n1. Bên mua phải trả phí.")
    assert compare(before, after).model_dump_json() == compare(before, after).model_dump_json()


@pytest.mark.parametrize("count", [40, 80, 160])
def test_many_consistently_updated_citations_complete_without_extra_review(count):
    old_parts = []
    new_parts = ["Điều 1. Điều bổ sung\n1. Nội dung mở đầu mới."]
    for number in range(1, count + 1):
        target = number % count + 1
        old_parts.append(f"Điều {number}. Hạng mục {number}\n"
                         f"1. Công việc {number} liên kết với Điều {target} tại phân khu {number}.")
        new_parts.append(f"Điều {number + 1}. Hạng mục {number}\n"
                         f"1. Công việc {number} liên kết với Điều {target + 1} tại phân khu {number}.")
    result = compare("\n".join(old_parts), "\n".join(new_parts))
    assert result.semantic_stage.status == "COMPLETE"
    reviewed = [row for row in result.alignments if row.needs_review]
    assert len(reviewed) == 1
    assert (reviewed[0].category, reviewed[0].node_type) == ("ADDED", "ARTICLE")


def test_moving_between_aligned_sections_with_the_same_title_changes_scope():
    first, second = "Chương I: Điều kiện", "Chương II: Điều kiện"
    article = "Điều 1. Kiểm tra"
    tail = "Điều 2. Hồ sơ"
    result = compare("\n".join((first, article, second, tail)), "\n".join((first, second, article, tail)))
    assert_high(paired_row(result, article), "STRUCTURAL_SCOPE_CHANGED")
    assert not paired_row(result, tail).needs_review


@pytest.mark.parametrize(("heading", "first", "second"), [
    ("Thanh toán", "Đợt một: Bên mua sẽ thanh toán 30% khi ký kết.",
     "Đợt hai: Bên mua sẽ thanh toán 70% sau khi nghiệm thu."),
    ("Thanh toán", "Đợt một: Bên mua có trách nhiệm thanh toán 30% khi ký kết.",
     "Đợt hai: Bên mua có trách nhiệm thanh toán 70% sau khi nghiệm thu."),
    ("Thanh toán", "Đợt một: thanh toán 30% khi ký kết.",
     "Đợt hai: thanh toán 70% sau khi nghiệm thu."),
    ("Hồ sơ hợp đồng", "Hợp đồng này được ưu tiên áp dụng trước phụ lục.",
     "Phụ lục được ưu tiên áp dụng trước bản chào giá."),
], ids=["se", "co-trach-nhiem", "no-modal", "document-precedence"])
def test_reordered_lexically_operative_clauses_require_order_review(heading, first, second):
    prefix = f"Điều 1. {heading}\n"
    result = compare(prefix + f"1. {first}\n2. {second}", prefix + f"1. {second}\n2. {first}")
    assert result.needs_review
    for clause in (f"1. {first}", f"2. {second}"):
        row = paired_row(result, clause)
        assert row.category in {"MOVED", "RENUMBERED"}
        assert_high(row, "STRUCTURAL_OPERATIVE_ORDER_CHANGED")


@pytest.mark.parametrize(("first", "second"), [
    ("“Ngày thanh toán” là ngày bên mua chuyển khoản cho bên bán.",
     "“Biên bản nghiệm thu” là văn bản xác nhận hoàn thành bàn giao."),
    ("Ngày thanh toán được hiểu là ngày bên mua chuyển khoản cho bên bán.",
     "Biên bản nghiệm thu được hiểu là văn bản xác nhận hoàn thành bàn giao."),
], ids=["quoted-term", "duoc-hieu-la"])
def test_reordered_definition_forms_outside_glossary_stay_low(first, second):
    prefix = "Điều 1. Danh mục\n"
    result = compare(prefix + f"1. {first}\n2. {second}", prefix + f"1. {second}\n2. {first}")
    assert any(row.category == "MOVED" for row in result.alignments)
    assert "STRUCTURAL_OPERATIVE_ORDER_CHANGED" not in result.warnings
    assert not result.needs_review


@pytest.mark.parametrize(("payment", "tail"), [
    ("Bên mua phải thanh toán", ", việc chậm trễ được hiểu là vi phạm."),
    ("Bên mua sẽ thanh toán", " và việc chậm trễ được hiểu là vi phạm."),
    ("Thanh toán", ", việc chậm trễ được hiểu là vi phạm."),
], ids=["obligation", "modal-without-comma", "no-modal"])
def test_reordered_payment_clauses_with_deemed_tail_require_order_review(payment, tail):
    prefix = "Điều 1. Thanh toán\n"
    first = f"{payment} 30% khi ký kết{tail}"
    second = f"{payment} 70% sau khi nghiệm thu{tail}"
    result = compare(prefix + f"1. {first}\n2. {second}", prefix + f"1. {second}\n2. {first}")
    assert result.needs_review
    for clause in (f"1. {first}", f"2. {second}"):
        row = paired_row(result, clause)
        assert row.category in {"MOVED", "RENUMBERED"}
        assert_high(row, "STRUCTURAL_OPERATIVE_ORDER_CHANGED")


@pytest.mark.parametrize(("heading", "first", "second"), [
    ("Danh mục", "“Ngày thanh toán” được hiểu là ngày bên mua phải chuyển khoản cho bên bán.",
     "“Biên bản nghiệm thu” được hiểu là văn bản bên bán phải lập khi bàn giao."),
    ("Định nghĩa", "Ngày thanh toán là ngày bên mua chuyển khoản cho bên bán.",
     "Biên bản nghiệm thu là văn bản xác nhận hoàn thành bàn giao."),
], ids=["quoted-deemed-term", "glossary-article"])
def test_reordered_glossary_terms_with_order_cues_stay_low(heading, first, second):
    prefix = f"Điều 1. {heading}\n"
    result = compare(prefix + f"1. {first}\n2. {second}", prefix + f"1. {second}\n2. {first}")
    assert not result.needs_review
    for clause in (f"1. {first}", f"2. {second}"):
        row = paired_row(result, clause)
        assert row.category in {"MOVED", "RENUMBERED"}
        assert row.review_priority in {"LOW", "MEDIUM"}
        assert "STRUCTURAL_OPERATIVE_ORDER_CHANGED" not in row.warnings


def test_reordered_payment_clauses_with_deemed_tail_without_modal_or_comma_require_order_review():
    prefix = "Điều 1. Thanh toán\n"
    first = "Bên mua thanh toán 30% khi ký kết và việc chậm trễ được hiểu là vi phạm."
    second = "Bên mua thanh toán 70% sau nghiệm thu và việc chậm trễ được hiểu là vi phạm."
    result = compare(prefix + f"1. {first}\n2. {second}", prefix + f"1. {second}\n2. {first}")
    assert result.needs_review
    for clause in (f"1. {first}", f"2. {second}"):
        row = paired_row(result, clause)
        assert row.category in {"MOVED", "RENUMBERED"}
        assert_high(row, "STRUCTURAL_OPERATIVE_ORDER_CHANGED")
