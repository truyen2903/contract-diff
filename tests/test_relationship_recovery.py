"""M7 (P5-RECOVERY Rev 5 + I-M7-1 + N5-2/N5-3) relationship recovery & S8 risk preservation tests."""

from __future__ import annotations

import copy
import pytest
from pydantic import ValidationError

from app.core.jobs import compare_structured_texts
from app.engines.alignment_budget import AlignmentBudget
from app.engines.compact_alignment import build_result, source_locations
from app.engines.relationship_recovery import (
    _common_run_residue_conflict,
    _is_strict_structural_or_punct_only,
)
from app.engines.review_priority import PRIORITY_RANK
from app.parsers.contract_parser import parse_contract_pages
from app.schemas.alignment import (
    StructuredComparisonResponse,
    serialize_structured_response,
)
from experiments.aedd.cases import get_cases


def _run_structured(old_text: str, new_text: str, *, budget: AlignmentBudget | None = None) -> dict:
    old_tree = parse_contract_pages([{"page_number": 1, "text": old_text}], "PLAIN_TEXT")
    new_tree = parse_contract_pages([{"page_number": 1, "text": new_text}], "PLAIN_TEXT")
    res = build_result(old_tree, new_tree, budget=budget)
    StructuredComparisonResponse.model_validate(res)
    serialize_structured_response(res)
    return res


def _raw_span_for_ev(res: dict, ev: dict) -> tuple[int, int] | None:
    nodes = {n["node_id"]: n for n in res[ev["side"] + "_document"]["nodes"]}
    locs = source_locations(nodes[ev["node_id"]]["source_segments"], ev["span"])
    if not locs:
        return None
    return (locs[0]["raw_start"], locs[-1]["raw_end"])


def test_dev_split_and_dev_merge_exact_move_and_label_evidence():
    """M7 §4: dev_split & dev_merge recover exact MOVE 1/1 and LABEL 1/1 raw spans."""
    for cid, expected_rt, expected_marker in (
        ("dev_split", "ONE_TO_MANY_SPLIT", "SPLIT"),
        ("dev_merge", "MANY_TO_ONE_MERGE", "MERGED"),
    ):
        case = next(c for c in get_cases() if c["id"] == cid)
        res = compare_structured_texts(case["old_text"], case["new_text"])
        StructuredComparisonResponse.model_validate(res)
        rels = [r for r in res["relations"] if r["relation_type"] == expected_rt]
        assert len(rels) == 1, cid
        rel = rels[0]
        assert rel["review_priority"] == "MEDIUM"
        assert rel["evidence_basis"] == "VERBATIM_POSITIONAL_SPLIT_MATCH"
        assert rel["needs_review"] is True
        assert "SPLIT_RESTRUCTURE_REVIEW" in rel["warnings"]

        # Verify gold MOVE and LABEL raw spans are hit 1/1
        move_gold = next(g for g in case["gold"] if g["kind"] == "MOVE")
        label_gold = next(g for g in case["gold"] if g["kind"] == "LABEL")
        ev_list = rel["evidence"]
        move_hit = False
        for ev in ev_list:
            j = ev.get("paired_with_index")
            if j is None or ev["side"] != "old":
                continue
            partner = ev_list[j]
            ro = _raw_span_for_ev(res, ev)
            rn = _raw_span_for_ev(res, partner)
            if (
                ro == (move_gold["old_span"]["start"], move_gold["old_span"]["end"])
                and rn == (move_gold["new_span"]["start"], move_gold["new_span"]["end"])
            ):
                move_hit = True
        assert move_hit, f"{cid}: MOVE gold span not matched"

        label_side = "new" if label_gold["new_span"] is not None else "old"
        gold_l = label_gold[label_side + "_span"]
        label_hit = any(
            ev["kind"] == "LABEL"
            and ev["side"] == label_side
            and _raw_span_for_ev(res, ev) == (gold_l["start"], gold_l["end"])
            for ev in ev_list
        )
        assert label_hit, f"{cid}: LABEL gold span not matched"

        # Every member row must carry the restructuring marker
        member_nodes = {(m["side"], m["node_id"]) for m in rel["members"]}
        for row in res["alignments"]:
            if ("old", row["old_node_id"]) in member_nodes or ("new", row["new_node_id"]) in member_nodes:
                assert expected_marker in row["change_types"]
                assert rel["relation_id"] in row["relation_ids"]


def test_dev_unrelated_zero_false_relations():
    """M7 §4: dev_unrelated produces 0 false recovery matches or relations."""
    case = next(c for c in get_cases() if c["id"] == "dev_unrelated")
    res = compare_structured_texts(case["old_text"], case["new_text"])
    StructuredComparisonResponse.model_validate(res)
    assert res["relations"] == []
    assert all(r["alignment_stage"] == "UNMATCHED" for r in res["alignments"])


def test_schema_validation_all_three_restructuring_types_and_cross_type():
    """SDM-3 / M7-2: Unpaired SPLIT (DELETED+ADDED+ADDED), unpaired MERGE (DELETED+DELETED+ADDED),
    MANY_TO_MANY_RESTRUCTURE (2x2), and CROSS_TYPE_MATCH with identical body & one-sided label."""
    # 1. Unpaired ONE_TO_MANY_SPLIT (single old clause completely split into 3 equal parts so Stage 1 leaves all unmatched)
    old_split = (
        "Điều 1. Quy định vận hành\n"
        "1. Bên cung cấp lắp đặt máy phát điện dự phòng tại tầng hầm tòa nhà. "
        "Kỹ sư trực vận hành kiểm tra áp suất dầu bôi trơn định kỳ hàng tuần. "
        "Đơn vị bảo trì lập biên bản nghiệm thu an toàn cháy nổ gửi ban quản lý."
    )
    new_split = (
        "Điều 1. Quy định vận hành\n"
        "1. Bên cung cấp lắp đặt máy phát điện dự phòng tại tầng hầm tòa nhà.\n"
        "2. Kỹ sư trực vận hành kiểm tra áp suất dầu bôi trơn định kỳ hàng tuần.\n"
        "3. Đơn vị bảo trì lập biên bản nghiệm thu an toàn cháy nổ gửi ban quản lý."
    )
    res_split = _run_structured(old_split, new_split)
    split_rels = [r for r in res_split["relations"] if r["relation_type"] == "ONE_TO_MANY_SPLIT"]
    assert len(split_rels) == 1
    assert len([m for m in split_rels[0]["members"] if m["role"] == "PART"]) == 3
    for row in res_split["alignments"]:
        if split_rels[0]["relation_id"] in row.get("relation_ids", []):
            assert "SPLIT" in row["change_types"]

    # 2. Unpaired MANY_TO_ONE_MERGE (exact reverse of 3-way split)
    res_merge = _run_structured(new_split, old_split)
    merge_rels = [r for r in res_merge["relations"] if r["relation_type"] == "MANY_TO_ONE_MERGE"]
    assert len(merge_rels) == 1
    assert len([m for m in merge_rels[0]["members"] if m["role"] == "PART"]) == 3
    for row in res_merge["alignments"]:
        if merge_rels[0]["relation_id"] in row.get("relation_ids", []):
            assert "MERGED" in row["change_types"]

    # 3. MANY_TO_MANY_RESTRUCTURE (anchored 2 old clauses reorganized into 3 new paragraphs:
    #    all 5 member rows receive "RESTRUCTURED", COMPLEX_RESTRUCTURING, needs_review=True, validating SDM-3!)
    s = [
        "Lắp đặt biến tần hạ thế công suất lớn cho hệ thống bơm.",
        "Hiệu chuẩn cảm biến áp suất hơi lò sấy nguyên liệu nông sản.",
        "Sơn phủ epoxy chống trượt bề mặt sàn kho lạnh bảo quản.",
        "Kiểm định van an toàn bình khí nén áp lực cao định kỳ.",
        "Thay thế màng lọc thẩm thấu ngược trạm xử lý nước thải.",
        "Đo đạc độ ẩm gỗ nguyên liệu trước công đoạn tẩm sấy công nghiệp.",
    ]
    old_m2m = (
        "Điều 1. Mở đầu\n1. Hai bên thống nhất phạm vi công việc khởi tạo theo biên bản ký ngày đầu.\n"
        f"Điều 2. Nhóm hạng mục A\n1. {s[0]} {s[1]} {s[2]}\n"
        f"Điều 3. Nhóm hạng mục B\n1. {s[3]} {s[4]} {s[5]}\n"
        "Điều 4. Kết thúc\n1. Đại diện hai bên xác nhận hoàn tất thanh lý và lưu giữ hồ sơ gốc."
    )
    new_m2m = (
        "Điều 1. Mở đầu\n1. Hai bên thống nhất phạm vi công việc khởi tạo theo biên bản ký ngày đầu.\n"
        "CHƯƠNG I: LẮP ĐẶT\n"
        f"{s[0]} {s[3]}\n"
        "CHƯƠNG II: KIỂM ĐỊNH\n"
        f"{s[1]} {s[4]}\n"
        "CHƯƠNG III: HOÀN THIỆN\n"
        f"{s[2]} {s[5]}\n"
        "Điều 4. Kết thúc\n1. Đại diện hai bên xác nhận hoàn tất thanh lý và lưu giữ hồ sơ gốc."
    )
    res_m2m = _run_structured(old_m2m, new_m2m)
    m2m_rels = [r for r in res_m2m["relations"] if r["relation_type"] == "MANY_TO_MANY_RESTRUCTURE"]
    assert len(m2m_rels) == 1
    rel_m2m = m2m_rels[0]
    assert "COMPLEX_RESTRUCTURING" in rel_m2m["warnings"]
    assert rel_m2m["needs_review"] is True
    assert PRIORITY_RANK[rel_m2m["review_priority"]] >= PRIORITY_RANK["HIGH"]
    for row in res_m2m["alignments"]:
        if rel_m2m["relation_id"] in row.get("relation_ids", []):
            assert "RESTRUCTURED" in row["change_types"]

    # 4. CROSS_TYPE_MATCH with identical body & one-sided None kappa (PARAGRAPH <-> CLAUSE, N4-2 parent_status=None)
    old_xtype = (
        "Nhà thầu thiết lập trạm quan trắc bụi mịn tự động tại cổng phía tây công trường xây dựng."
    )
    new_xtype = (
        "Điều 1. Giám sát môi trường\n"
        "1. Nhà thầu thiết lập trạm quan trắc bụi mịn tự động tại cổng phía tây công trường xây dựng."
    )
    res_xtype = _run_structured(old_xtype, new_xtype)
    xrels = [r for r in res_xtype["relations"] if r["relation_type"] == "CROSS_TYPE_MATCH"]
    assert len(xrels) == 1
    xrow = next(r for r in res_xtype["alignments"] if r.get("cross_type_match"))
    assert xrow["alignment_stage"] == "STAGE3_RECOVERY"
    assert xrow["parent_status"] is None
    assert xrow["parent_changed"] is None
    assert xrow["node_type"] == "PARAGRAPH"
    assert xrow["new_node_type"] == "CLAUSE"
    assert xrow["category"] == "UNCHANGED"
    assert xrow["change_types"] == ["LABEL_CHANGED"]
    assert xrow["label_change"] is not None
    assert xrow["label_change"]["kind"] == "ADDED"
    assert "CROSS_TYPE_ALIGNMENT" in xrow["warnings"]
    assert "AMBIGUOUS_CLAUSE_ALIGNMENT" in xrow["warnings"]
    assert xrow["needs_review"] is True


def test_strict_verbatim_split_with_money_downgrades_only_when_purely_verbatim():
    """N-M7-1 / N5-3: Clean verbatim split of a money sentence sets MEDIUM + VERBATIM_POSITIONAL_SPLIT_MATCH."""
    old_text = (
        "Điều 1. Phí lưu kho\n"
        "1. Bên B bảo quản toàn bộ lô hàng điện tử tại kho lạnh đạt chuẩn. Phí giữ là 5 triệu đồng."
    )
    new_text = (
        "Điều 1. Phí lưu kho\n"
        "1. Bên B bảo quản toàn bộ lô hàng điện tử tại kho lạnh đạt chuẩn.\n"
        "2. Phí giữ là 5 triệu đồng."
    )
    res = _run_structured(old_text, new_text)
    rels = [r for r in res["relations"] if r["relation_type"] == "ONE_TO_MANY_SPLIT"]
    assert len(rels) == 1
    rel = rels[0]
    assert rel["review_priority"] == "MEDIUM"
    assert rel["evidence_basis"] == "VERBATIM_POSITIONAL_SPLIT_MATCH"
    assert rel["needs_review"] is True
    assert "SPLIT_RESTRUCTURE_REVIEW" in rel["warnings"]
    assert "CRITICAL_PRIORITY_CHANGE" not in rel["warnings"]

    member_rows = [r for r in res["alignments"] if rel["relation_id"] in r.get("relation_ids", [])]
    assert len(member_rows) == 2
    for row in member_rows:
        assert row["review_priority"] == "MEDIUM"
        assert row["evidence_basis"] == "VERBATIM_POSITIONAL_SPLIT_MATCH"
        assert row["needs_review"] is True
        # N5-3: pairing_status enum untouched
        for d in row["entity_deltas"]:
            assert d["pairing_status"] in {"PAIRED", "ADDED", "DELETED", "AMBIGUOUS"}


def test_mandatory_i_m7_1_moved_money_with_exception_keeps_both_member_rows_critical():
    """MANDATORY CONDITION I-M7-1: Split with added exception 'trừ lỗi bên thuê' + moved money sentence
    MUST keep BOTH member rows CRITICAL (base row MUST NOT fall to MEDIUM!)."""
    old_text = (
        "Điều 1. Bồi thường thiệt hại\n"
        "1. Bên B bồi thường toàn bộ thiệt hại hàng hóa phát sinh tại kho lạnh trung tâm. "
        "Phí bồi thường tối đa là 5 triệu đồng."
    )
    new_text = (
        "Điều 1. Bồi thường thiệt hại\n"
        "1. Bên B bồi thường toàn bộ thiệt hại hàng hóa phát sinh tại kho lạnh trung tâm, trừ lỗi bên thuê.\n"
        "2. Phí bồi thường tối đa là 5 triệu đồng."
    )
    res = _run_structured(old_text, new_text)
    rels = [r for r in res["relations"] if r["relation_type"] == "ONE_TO_MANY_SPLIT"]
    assert len(rels) == 1
    rel = rels[0]
    assert rel["review_priority"] == "CRITICAL"
    assert rel["evidence_basis"] is None
    assert rel["needs_review"] is True
    assert "CRITICAL_PRIORITY_CHANGE" in rel["warnings"]

    member_rows = [r for r in res["alignments"] if rel["relation_id"] in r.get("relation_ids", [])]
    assert len(member_rows) == 2
    for row in member_rows:
        assert row["review_priority"] == "CRITICAL", f"I-M7-1 violated on row {row['old_node_id']}->{row['new_node_id']}"
        assert row.get("evidence_basis") is None
        assert row["needs_review"] is True
        assert any(d["signal_type"] == "MONEY_CHANGE" for d in row["entity_deltas"])


@pytest.mark.parametrize(
    "exception_clause",
    [
        "trừ lỗi bên thuê",
        "trừ trường hợp bất khả kháng",
    ],
)
def test_r4_m7_1_exception_added_splits_never_drop_to_medium(exception_clause: str):
    """R4-M7-1: Non-money split adding scope exception MUST NOT drop to MEDIUM or VERBATIM_POSITIONAL_SPLIT_MATCH."""
    old_text = (
        "Điều 1. Trách nhiệm vận chuyển\n"
        "1. Bên B bồi thường toàn bộ thiệt hại hàng hóa phát sinh tại kho lạnh trung tâm. "
        "Bên B bàn giao chứng từ vận chuyển cho bên A."
    )
    new_text = (
        "Điều 1. Trách nhiệm vận chuyển\n"
        f"1. Bên B bồi thường toàn bộ thiệt hại hàng hóa phát sinh tại kho lạnh trung tâm, {exception_clause}.\n"
        "2. Bên B bàn giao chứng từ vận chuyển cho bên A."
    )
    res = _run_structured(old_text, new_text)
    rels = [r for r in res["relations"] if r["relation_type"] == "ONE_TO_MANY_SPLIT"]
    assert len(rels) == 1
    rel = rels[0]
    assert PRIORITY_RANK[rel["review_priority"]] >= PRIORITY_RANK["HIGH"]
    assert rel["review_priority"] != "MEDIUM"
    assert rel["evidence_basis"] is None
    assert rel["needs_review"] is True


def test_n5_2_percent_and_minus_punctuation_rejected_by_rule5():
    """N5-2: Closed sentence punctuation set {.,;:} MUST exclude '%' and '-'."""
    assert _is_strict_structural_or_punct_only(".;,:") is True
    assert _is_strict_structural_or_punct_only("%") is False
    assert _is_strict_structural_or_punct_only("-") is False
    assert _is_strict_structural_or_punct_only("+") is False
    assert _is_strict_structural_or_punct_only("()") is False


def test_n_m7_1_duplicate_amount_drop_and_altered_amount_stay_critical():
    """N-M7-1: Duplicate money entity drop cannot reuse same target; altered 5->8 triệu stays CRITICAL."""
    # Case A: Duplicate 5 triệu đồng where one copy is dropped
    old_dup = (
        "Điều 1. Phí lưu kho\n"
        "1. Khoản đặt cọc bảo đảm là 5 triệu đồng. Phí giữ hàng định kỳ là 5 triệu đồng."
    )
    new_dup = (
        "Điều 1. Phí lưu kho\n"
        "1. Khoản đặt cọc bảo đảm miễn thu hoàn toàn.\n"
        "2. Phí giữ hàng định kỳ là 5 triệu đồng."
    )
    res_dup = _run_structured(old_dup, new_dup)
    assert any(r["review_priority"] == "CRITICAL" for r in res_dup["alignments"])
    for rel in res_dup["relations"]:
        assert rel["review_priority"] == "CRITICAL"
        assert rel["evidence_basis"] is None

    # Case B: Altered amount 5 triệu -> 8 triệu during split
    old_alt = (
        "Điều 1. Phí lưu kho\n"
        "1. Bên B bảo quản toàn bộ lô hàng điện tử tại kho lạnh đạt chuẩn. Phí giữ là 5 triệu đồng."
    )
    new_alt = (
        "Điều 1. Phí lưu kho\n"
        "1. Bên B bảo quản toàn bộ lô hàng điện tử tại kho lạnh đạt chuẩn.\n"
        "2. Phí giữ là 8 triệu đồng."
    )
    res_alt = _run_structured(old_alt, new_alt)
    rels = [r for r in res_alt["relations"] if r["relation_type"] == "ONE_TO_MANY_SPLIT"]
    assert len(rels) == 1
    assert rels[0]["review_priority"] == "CRITICAL"
    assert rels[0]["evidence_basis"] is None
    assert any(
        r["review_priority"] == "CRITICAL"
        and any(d["signal_type"] == "MONEY_CHANGE" for d in r["entity_deltas"])
        for r in res_alt["alignments"]
    )


def test_m7_1_r4_m7_2_shared_preamble_altered_first_word_and_shared_suffix_s8():
    """M7-1 / R4-M7-2: Shared-preamble, altered-first-word, and shared-suffix counterexamples
    either reject via common-run residue check OR preserve S8 priority >= P_base + AMBIGUOUS + needs_review."""
    # 1. Altered-first-word shared preamble (unit check + end-to-end)
    u1 = (
        "Trong suốt thời hạn hiệu lực của thỏa thuận dịch vụ khung ký kết giữa hai bên tại Hà Nội, "
        "bên cung cấp có trách nhiệm bảo mật toàn bộ hồ sơ tài chính và phạt 50 triệu đồng nếu rò rỉ."
    )
    v1 = (
        "Suốt thời hạn hiệu lực của thỏa thuận dịch vụ khung ký kết giữa hai bên tại Hà Nội, "
        "nhà thầu tiến hành sơn lại mái tôn nhà xưởng và thay máng xối bằng tôn kẽm."
    )
    idf_stub = {w: 2.0 for w in set((u1 + " " + v1).lower().split())}
    assert _common_run_residue_conflict(u1, v1, idf_stub) is True

    res1 = _run_structured(f"Điều 1. Quy định\n1. {u1}", f"Điều 1. Quy định\n1. {v1}")
    # Must either stay unmatched OR preserve CRITICAL (from 50 triệu đồng P_base) + AMBIGUOUS + needs_review
    assert any(r["review_priority"] == "CRITICAL" and r["needs_review"] for r in res1["alignments"])
    for r in res1["alignments"]:
        if r["alignment_stage"] == "STAGE3_RECOVERY":
            assert r["review_priority"] == "CRITICAL"
            assert "AMBIGUOUS_CLAUSE_ALIGNMENT" in r["warnings"]
            assert r["needs_review"] is True

    # 2. Shared suffix with proper noun 'công ty' (R4-M7-2 honest S8 verification)
    u2 = (
        "Công ty bảo mật dữ liệu khách hàng tuyệt đối và thanh toán 100 triệu đồng tiền phạt "
        "theo đúng quy trình quản trị rủi ro nội bộ ban hành tại trụ sở chính."
    )
    v2 = (
        "Công ty sửa chữa mái nhà xưởng bằng thép mạ kẽm và nghiệm thu hệ thống thoát nước "
        "theo đúng quy trình quản trị rủi ro nội bộ ban hành tại trụ sở chính."
    )
    res2 = _run_structured(f"Điều 1. Quản trị\n1. {u2}", f"Điều 1. Quản trị\n1. {v2}")
    # S8 guarantees CRITICAL (from 100 triệu đồng) is NEVER downgraded!
    assert any(r["review_priority"] == "CRITICAL" and r["needs_review"] for r in res2["alignments"])
    for r in res2["alignments"]:
        if r["alignment_stage"] == "STAGE3_RECOVERY":
            assert r["review_priority"] == "CRITICAL"
            assert "AMBIGUOUS_CLAUSE_ALIGNMENT" in r["warnings"]
            assert r["needs_review"] is True


def test_asymmetric_95_5_split_and_no_anchor_split():
    """M7 §4: Asymmetric 95/5 split and zero-anchor split (s_nbr=0.0) recover cleanly."""
    long_part = (
        "Nhà thầu thi công hoàn thiện hệ thống phòng cháy chữa cháy tự động cho toàn bộ khối tháp văn phòng "
        "bao gồm đường ống cấp nước áp lực cao, đầu phun sprinkler tiêu chuẩn quốc tế, tủ trung tâm báo cháy "
        "địa chỉ thông minh và kiểm định áp lực nghiệm thu bởi cơ quan cảnh sát phòng cháy chữa cháy có thẩm quyền."
    )
    short_part = "Bàn giao chìa khóa tủ báo cháy."
    old_text = f"Điều 1. Hạng mục PCCC\n1. {long_part} {short_part}"
    new_text = f"Điều 1. Hạng mục PCCC\n1. {long_part}\n2. {short_part}"
    res = _run_structured(old_text, new_text)
    rels = [r for r in res["relations"] if r["relation_type"] == "ONE_TO_MANY_SPLIT"]
    assert len(rels) == 1
    assert rels[0]["review_priority"] == "MEDIUM"
    assert rels[0]["evidence_basis"] == "VERBATIM_POSITIONAL_SPLIT_MATCH"


def test_recovery_budget_exceeded_graceful_degradation():
    """M7 §1.2: Exceeding max_recovery_work stops recovery cleanly, emits RECOVERY_BUDGET_EXCEEDED & PARTIAL."""
    case = next(c for c in get_cases() if c["id"] == "dev_split")
    tight_budget = AlignmentBudget(max_recovery_work=10)
    res = _run_structured(case["old_text"], case["new_text"], budget=tight_budget)
    assert "RECOVERY_BUDGET_EXCEEDED" in res["warnings"]
    assert res["needs_review"] is True
    assert res["routing_metadata"]["processing_status"] == "PARTIAL"
    assert "RECOVERY_BUDGET_EXCEEDED" in res["routing_metadata"]["limitations"]


def test_sdm_1_all_8_relation_invariants_negative_validation():
    """SHARED-DATA-MODEL §1.2: All 8 SDM-1 relation invariants reject malformed payloads."""
    case = next(c for c in get_cases() if c["id"] == "dev_split")
    base = compare_structured_texts(case["old_text"], case["new_text"])
    StructuredComparisonResponse.model_validate(base)
    base_rel = base["relations"][0]

    # 1. Duplicate relation_id
    p1 = copy.deepcopy(base)
    p1["relations"].append(copy.deepcopy(base_rel))
    with pytest.raises(ValidationError, match="duplicate relation_id"):
        StructuredComparisonResponse.model_validate(p1)

    # 2. Invalid per-type member role cardinality (ONE_TO_MANY_SPLIT with only 1 PART)
    p2 = copy.deepcopy(base)
    p2["relations"][0]["members"] = p2["relations"][0]["members"][:2]
    with pytest.raises(ValidationError, match="ONE_TO_MANY_SPLIT"):
        StructuredComparisonResponse.model_validate(p2)

    # 3. Duplicate (side, node_id) in restructuring relation
    p3 = copy.deepcopy(base)
    p3["relations"][0]["members"][2]["node_id"] = p3["relations"][0]["members"][1]["node_id"]
    with pytest.raises(ValidationError, match="duplicate"):
        StructuredComparisonResponse.model_validate(p3)

    # 4. Evidence referencing non-member node
    p4 = copy.deepcopy(base)
    p4["relations"][0]["evidence"][0]["node_id"] = "n0001"
    with pytest.raises(ValidationError, match="non-member"):
        StructuredComparisonResponse.model_validate(p4)

    # 5. Asymmetric paired_with_index
    p5 = copy.deepcopy(base)
    p5["relations"][0]["evidence"][0]["paired_with_index"] = 2
    with pytest.raises(ValidationError, match="paired_with_index"):
        StructuredComparisonResponse.model_validate(p5)

    # 6. Broken bidirectional row.relation_ids link
    p6 = copy.deepcopy(base)
    for row in p6["alignments"]:
        row["relation_ids"] = []
    with pytest.raises(ValidationError, match="relation_ids"):
        StructuredComparisonResponse.model_validate(p6)

    # 7. Node claimed by multiple restructuring relations (span-claim exclusivity)
    p7 = copy.deepcopy(base)
    second_rel = copy.deepcopy(base_rel)
    second_rel["relation_id"] = "rel-split-9999"
    p7["relations"].append(second_rel)
    for row in p7["alignments"]:
        if row.get("relation_ids"):
            row["relation_ids"].append("rel-split-9999")
    with pytest.raises(ValidationError, match="multiple restructuring"):
        StructuredComparisonResponse.model_validate(p7)

    # 8. CRITICAL relation with needs_review=False (or inconsistent warnings)
    p8 = copy.deepcopy(base)
    p8["relations"][0]["review_priority"] = "CRITICAL"
    p8["relations"][0]["warnings"] = []
    p8["relations"][0]["needs_review"] = False
    with pytest.raises(ValidationError, match="critical relation"):
        StructuredComparisonResponse.model_validate(p8)
