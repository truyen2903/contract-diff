"""M5 (P3-ROUTER) Two-Stage Adaptive Router & Wrap-Invariant PARAGRAPH_MOVE verification suite."""

import json
import pathlib

from app.core.jobs import compare_structured_texts
from app.engines.alignment_budget import AlignmentBudget
from app.engines.compact_alignment import build_result
from app.engines.review_priority import PRIORITY_RANK
from app.parsers.contract_parser import parse_contract_text
from app.schemas.alignment import StructuredComparisonResponse
from experiments.aedd.cases import get_cases


FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def _run_pair(old_text: str, new_text: str, *, force_full: bool = False):
    budget = AlignmentBudget()
    res = build_result(
        parse_contract_text(old_text),
        parse_contract_text(new_text),
        budget=budget,
        force_full_structured=force_full,
    )
    StructuredComparisonResponse.model_validate(res)
    return res, budget


def _compare_core_fields(a: dict, b: dict):
    assert len(a["alignments"]) == len(b["alignments"])
    for ra, rb in zip(a["alignments"], b["alignments"]):
        for key in ("old_node_id", "new_node_id", "node_type", "category", "change_types",
                    "warnings", "needs_review", "review_priority", "entity_deltas"):
            assert ra[key] == rb[key], f"Mismatch on {key}: {ra[key]} != {rb[key]}"
    assert a["warnings"] == b["warnings"]
    assert a["needs_review"] == b["needs_review"]


def test_m5_1_short_case_variant_counterexample_falls_through_to_full_structured():
    """Claude M5-1 counterexample: short (< 20-char) case-variant clauses MUST fall through to FULL_STRUCTURED."""
    doc = "Điều 1. Hồ sơ\n1. Bản gốc\n2. BẢN GỐC\n3. Bản Gốc"
    fast, _ = _run_pair(doc, doc, force_full=False)
    full, _ = _run_pair(doc, doc, force_full=True)
    assert fast["routing_metadata"]["decisions"][0]["route_class"] == "FULL_STRUCTURED"
    assert fast["routing_metadata"]["processing_status"] == "COMPLETE"
    _compare_core_fields(fast, full)
    clauses = [r for r in fast["alignments"] if r["node_type"] == "CLAUSE"]
    assert all("AMBIGUOUS_CLAUSE_ALIGNMENT" in r["warnings"] for r in clauses)
    assert all(r["second_best_gap"] == 0.0 for r in clauses)
    assert all(r["needs_review"] is True for r in clauses)


def test_certified_shortcut_differential_against_full_structured():
    # (a) Identical doc with >= 20-char unique similar clauses
    doc_unique = (
        "Điều 1: Thanh toán và bàn giao hàng hóa tại kho trung tâm\n"
        "1. Bên mua thanh toán đầy đủ giá trị đợt một trong vòng mười lăm ngày làm việc.\n"
        "2. Bên mua thanh toán đầy đủ giá trị đợt hai trong vòng mười lăm ngày làm việc."
    )
    fast_u, b_fast_u = _run_pair(doc_unique, doc_unique, force_full=False)
    full_u, _ = _run_pair(doc_unique, doc_unique, force_full=True)
    assert fast_u["routing_metadata"]["decisions"][0]["route_class"] == "CERTIFIED_SHORTCUT"
    assert b_fast_u.used.get("score_work", 0) == 0
    assert all(r["alternative_candidates"] == [] for r in fast_u["alignments"])
    _compare_core_fields(fast_u, full_u)

    # (b) Identical doc with >= 20-char exact duplicates
    doc_dup = (
        "Điều 1: Quy định bảo mật thông tin kỹ thuật của dự án\n"
        "1. Điều khoản bảo mật thông tin giống nhau hoàn toàn và đủ dài.\n"
        "2. Điều khoản bảo mật thông tin giống nhau hoàn toàn và đủ dài."
    )
    fast_d, b_fast_d = _run_pair(doc_dup, doc_dup, force_full=False)
    full_d, _ = _run_pair(doc_dup, doc_dup, force_full=True)
    assert fast_d["routing_metadata"]["decisions"][0]["route_class"] == "CERTIFIED_SHORTCUT"
    assert b_fast_d.used.get("score_work", 0) == 0
    _compare_core_fields(fast_d, full_d)
    dup_clauses = [r for r in fast_d["alignments"] if r["node_type"] == "CLAUSE"]
    assert all("AMBIGUOUS_CLAUSE_ALIGNMENT" in r["warnings"] and r["second_best_gap"] == 0.0 and r["needs_review"] for r in dup_clauses)

    # (c) Identical doc with unresolved cross-reference & parser numbering warnings
    doc_warn = (
        "Điều 1: Quy định dẫn chiếu nội bộ và kiểm tra tài liệu\n"
        "2. Các bên thực hiện theo quy định tại khoản nêu trên trong suốt thời hạn."
    )
    fast_w, _ = _run_pair(doc_warn, doc_warn, force_full=False)
    full_w, _ = _run_pair(doc_warn, doc_warn, force_full=True)
    assert fast_w["routing_metadata"]["decisions"][0]["route_class"] == "CERTIFIED_SHORTCUT"
    _compare_core_fields(fast_w, full_w)
    assert "UNRESOLVED_CROSS_REFERENCE" in fast_w["warnings"]
    assert "NON_CONSECUTIVE_CLAUSE_NUMBER" in fast_w["old_document"]["nodes"][1]["warnings"]


def test_exact_match_hash_sensitivity_and_per_document_independence():
    base = "CHƯƠNG I. QUY ĐỊNH CHUNG\nĐiều 1: Thanh toán hợp đồng dịch vụ\n1. Bên mua thanh toán đầy đủ trong vòng 30 ngày."
    # Changing ONLY title, ONLY number_label, or ONLY section_context MUST NOT trigger EXACT_MATCH
    for variant in (
        base.replace("Thanh toán hợp đồng dịch vụ", "Bàn giao hợp đồng dịch vụ"),
        base.replace("Điều 1:", "Điều 2:"),
        base.replace("CHƯƠNG I. QUY ĐỊNH CHUNG", "CHƯƠNG II. QUY ĐỊNH RIÊNG"),
    ):
        res, _ = _run_pair(base, variant)
        assert res["routing_metadata"]["decisions"][0]["stage1_strategy"] != "EXACT_MATCH"

    # Per-document parse independence: editing/reordering new_text leaves old_document bit-identical
    r1, _ = _run_pair(base, base)
    r2, _ = _run_pair(base, "Điều 9: Hoàn toàn khác\n1. Nội dung mới hoàn toàn khác biệt.")
    assert r1["old_document"] == r2["old_document"]


def test_rewrap_invariance_emits_zero_paragraph_moves():
    """M5-2: Re-wrapping a single or multi-sentence paragraph across physical lines emits 0 PARAGRAPH_MOVE relations."""
    p_old = (
        "Điều 1: Quy trình bàn giao\n"
        "Bên mua kiểm tra toàn bộ hồ sơ chứng từ và đối chiếu số lượng thực tế tại kho trung tâm.\n"
        "Bên bán xuất hóa đơn giá trị gia tăng hợp lệ trong vòng năm ngày làm việc."
    )
    p_new = (
        "Điều 1: Quy trình bàn giao\n"
        "Bên mua kiểm tra toàn bộ hồ sơ chứng từ\nvà đối chiếu số lượng thực tế tại kho trung tâm. "
        "Bên bán xuất hóa đơn\ngiá trị gia tăng hợp lệ trong vòng năm ngày làm việc."
    )
    res, _ = _run_pair(p_old, p_new)
    assert res["relations"] == []

    # Even with a word edit inside a re-wrapped single paragraph -> 0 PARAGRAPH_MOVE relations
    p_edit = p_new.replace("năm ngày", "bảy ngày")
    res_edit, _ = _run_pair(p_old, p_edit)
    assert res_edit["relations"] == []


def test_paragraph_move_boundaries_dev_case_and_s8_guard():
    # 1. Explicit blank-line separated paragraphs inside PARAGRAPH node (unstructured)
    para_a = "Bên phụ trách treo thẻ màu cam và ghi nhận mã kiểm tra vào sổ theo dõi."
    para_b = "Bên nhận kiểm đếm số khay và tình trạng niêm phong trước khi bàn giao kho."
    old_u = para_a + "\n\n" + para_b
    new_u = para_b + "\n\n" + para_a
    res_u, _ = _run_pair(old_u, new_u)
    assert res_u["alignments"][0]["node_type"] == "PARAGRAPH"
    assert res_u["alignments"][0]["category"] == "MODIFIED"  # Schema-legal, never illegal PARAGRAPH MOVED
    assert len(res_u["relations"]) == 1
    rel = res_u["relations"][0]
    assert rel["relation_type"] == "PARAGRAPH_MOVE"
    assert rel["relation_id"] in res_u["alignments"][0]["relation_ids"]
    assert rel["needs_review"] is True

    # 2. dev_moved_paragraph case emits exact PARAGRAPH_MOVE matching gold span
    cases = {c["id"]: c for c in get_cases()}
    mp = cases["dev_moved_paragraph"]
    res_mp = compare_structured_texts(mp["old_text"], mp["new_text"])
    StructuredComparisonResponse.model_validate(res_mp)
    assert len(res_mp["relations"]) == 1
    mp_rel = res_mp["relations"][0]
    assert mp_rel["relation_type"] == "PARAGRAPH_MOVE"
    old_node = res_mp["old_document"]["nodes"][0]
    new_node = res_mp["new_document"]["nodes"][0]
    old_m = next(m for m in mp_rel["members"] if m["side"] == "old")
    new_m = next(m for m in mp_rel["members"] if m["side"] == "new")
    assert old_node["own_text"][old_m["span"]["start"]:old_m["span"]["end"]] == "Bên phụ trách treo thẻ màu cam."
    assert new_node["own_text"][new_m["span"]["start"]:new_m["span"]["end"]] == "Bên phụ trách treo thẻ màu cam."

    # 3. Moved paragraph with negation/number change flags guard & preserves S8 (never lowers owning row priority)
    para_stable_long = (
        "Bên nhận kiểm đếm đầy đủ số khay, tình trạng niêm phong, tem bảo vệ và lập biên bản bàn giao "
        "tại kho lưu trữ trung tâm trước khi kết thúc ca trực theo đúng quy định hiện hành."
    )
    para_a_edit = "Bên phụ trách không treo thẻ màu cam và ghi nhận mã kiểm tra vào sổ theo dõi."
    res_neg, _ = _run_pair(para_a + "\n\n" + para_stable_long, para_stable_long + "\n\n" + para_a_edit)
    assert len(res_neg["relations"]) == 1
    assert "UNEXPLAINED_NEGATION_CHANGE" in res_neg["relations"][0]["warnings"]
    assert res_neg["alignments"][0]["needs_review"] is True
    assert PRIORITY_RANK[res_neg["alignments"][0]["review_priority"]] >= PRIORITY_RANK["MEDIUM"]

    # 4. dev_identical (CERTIFIED_SHORTCUT, score_work==0) & dev_no_articles (TEXT_DIFF) & frozen M2 fixture
    ident = cases["dev_identical"]
    res_id, b_id = _run_pair(ident["old_text"], ident["new_text"])
    assert res_id["routing_metadata"]["decisions"][0]["route_class"] == "CERTIFIED_SHORTCUT"
    assert b_id.used.get("score_work", 0) == 0

    no_art = cases["dev_no_articles"]
    res_na, _ = _run_pair(no_art["old_text"], no_art["new_text"])
    assert res_na["routing_metadata"]["decisions"][0]["stage1_strategy"] == "TEXT_DIFF"

    frozen = json.loads((FIXTURES / "b3_v2_m2_frozen.json").read_text(encoding="utf-8"))
    StructuredComparisonResponse.model_validate(frozen)
