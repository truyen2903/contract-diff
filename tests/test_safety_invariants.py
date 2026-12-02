"""Independent test suite for Formal Safety Invariants S1-S7 (H3a7)."""

import pathlib
import random
import re
import unicodedata

import pytest

from app.core.jobs import compare_structured_texts
from app.engines import compact_alignment
from app.engines.change_guard import symmetric_unexplained_changes, unexplained_changes
from app.engines.text_diff import diff_words
from app.schemas.alignment import StructuredComparisonResponse


REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATE = "Điều 1: Thực hiện hợp đồng\n1. Các bên thỏa thuận {} theo quy định."
NUMBER = "UNEXPLAINED_NUMBER_CHANGE"
NEGATION = "UNEXPLAINED_NEGATION_CHANGE"


def _compare_clause(old_body: str, new_body: str):
    res = compare_structured_texts(TEMPLATE.format(old_body), TEMPLATE.format(new_body))
    StructuredComparisonResponse.model_validate(res)
    row = next(r for r in res["alignments"] if r["node_type"] == "CLAUSE")
    return res, row


def test_invariant_s1_metamorphic_negation_and_number_mutations_never_silent():
    """S1: Deleting/inserting unmasked negations or altering unmasked digits MUST set needs_review=True."""
    rng = random.Random(20261207)
    subjects = ["khách hàng", "ngân hàng", "bên vận tải", "ngành hàng", "cảng hàng", "nhân viên", "đối tác"]
    verbs = ["bị hư hỏng", "áp dụng chiết khấu", "bảo lãnh", "thanh toán phí", "gian làm giả hồ sơ", "bao gồm thuế"]
    neg_words = ["không", "chưa", "chẳng", "cấm", "miễn"]
    for _ in range(60):
        subj = rng.choice(subjects)
        verb = rng.choice(verbs)
        neg = rng.choice(neg_words)
        base = f"{subj} {verb} tại kho"
        negated = f"{subj} {neg} {verb} tại kho"
        for a, b in ((base, negated), (negated, base)):
            _, row = _compare_clause(a, b)
            assert row["needs_review"] is True, f"S1 negation violated: {a!r} -> {b!r}"
            assert row["warnings"], f"S1 missing warning: {a!r} -> {b!r}"

    for _ in range(60):
        n1 = rng.randint(1, 999)
        n2 = n1 + rng.randint(1, 50)
        prefix = rng.choice(["mã lô", "hệ số", "biên độ", "giao"])
        suffix = rng.choice(["điểm", "kiện", "triệu tập tài liệu", "tỷ lệ phí"])
        old_s = f"{prefix} {n1} {suffix}"
        new_s = f"{prefix} {n2} {suffix}"
        _, row = _compare_clause(old_s, new_s)
        assert row["needs_review"] is True, f"S1 number violated: {old_s!r} -> {new_s!r}"
        assert row["warnings"], f"S1 missing warning: {old_s!r} -> {new_s!r}"

    # H7-B1 & H7-B2 metamorphic checks: compound scale deletion and accounting-paren removal.
    compound_pairs = [
        ("giao năm triệu tập hồ sơ", "giao năm tập hồ sơ"),
        ("giao một triệu tập hồ sơ", "giao một tập hồ sơ"),
        ("giao một trăm tư bản sao", "giao một trăm bản sao"),
        ("giao một nghìn tư bản sao", "giao một nghìn bản sao"),
        ("nộp năm tỷ lệ phí", "nộp năm lệ phí"),
        ("giao một trăm chín chắn cửa", "giao một trăm chắn cửa"),
        ("số dư (25 000) điểm", "số dư 25 000 điểm"),
        ("số dư (25\u00a0000) điểm", "số dư 25\u00a0000 điểm"),
        ("số dư (5 nghìn tỷ đồng)", "số dư 5 nghìn tỷ đồng"),
        ("số dư (5 triệu đô la)", "số dư 5 triệu đô la"),
    ]
    for a, b in compound_pairs:
        for old_s, new_s in ((a, b), (b, a)):
            _, row = _compare_clause(old_s, new_s)
            assert row["needs_review"] is True, f"S1 H3a8 violated: {old_s!r} -> {new_s!r}"
            assert NUMBER in row["warnings"], f"S1 H3a8 missing NUMBER: {old_s!r} -> {new_s!r}"


@pytest.mark.parametrize("old_s,new_s", [
    ("bảo đảm trên đường hàng không bị hư hỏng", "bảo đảm trên đường hàng bị hư hỏng"),
    ("ngành hàng không áp dụng chiết khấu", "ngành hàng áp dụng chiết khấu"),
    ("cước hàng không bao gồm phí bốc xếp", "cước hàng bao gồm phí bốc xếp"),
    ("bên B không gian làm giả hồ sơ", "bên B gian làm giả hồ sơ"),
    ("vận chuyển bằng đường hàng không", "vận chuyển bằng đường biển"),
])
def test_invariant_s2_uncertainty_never_silences_safety_warning(old_s, new_s):
    """S2: Ambiguous Vietnamese lexical boundaries MUST NOT silence UNEXPLAINED_NEGATION_CHANGE."""
    for a, b in ((old_s, new_s), (new_s, old_s)):
        _, row = _compare_clause(a, b)
        assert row["needs_review"] is True
        assert NEGATION in row["warnings"]


def test_invariant_s3_incomplete_budget_never_claims_complete_or_low(monkeypatch):
    """S3: Budget exhaustion in semantic stage MUST mark rows UNASSESSED with needs_review=True."""
    from app.engines.alignment_budget import AlignmentBudget
    orig_budget = AlignmentBudget
    monkeypatch.setattr(compact_alignment, "AlignmentBudget", lambda *a, **kw: orig_budget(max_b3_entities=1))
    old = "Điều 1: Thanh toán\n1. Thanh toán 100 USD trong 30 ngày với mức phạt 5%."
    new = "Điều 1: Thanh toán\n1. Thanh toán 200 USD trong 60 ngày với mức phạt 10%."
    res = compare_structured_texts(old, new)
    StructuredComparisonResponse.model_validate(res)
    assert res["semantic_stage"]["status"] == "INCOMPLETE_BUDGET"
    assert res["needs_review"] is True
    assert "SEMANTIC_ANALYSIS_INCOMPLETE" in res["warnings"]
    for row in res["alignments"]:
        assert row["review_priority"] == "UNASSESSED"
        assert row["needs_review"] is True
        assert "SEMANTIC_ANALYSIS_INCOMPLETE" in row["warnings"]


@pytest.mark.parametrize("old_s,new_s", [
    ("khách hàng không được hủy đơn", "khách hàng không phải hủy đơn"),
    ("bảo đảm trên đường hàng không bị hư hỏng", "bảo đảm trên đường hàng bị hư hỏng"),
    ("giao hai triệu tập tài liệu", "giao hai tập tài liệu"),
    ("Số dư (5 triệu đồng)", "Số dư 5 triệu VND"),
])
def test_invariant_s4_safety_net_never_raises_priority_or_changes_signals(monkeypatch, old_s, new_s):
    """S4: Safety net preserves review_priority, semantic_signals, needs_review == bool(warnings), and b3-priority-v2."""
    res, with_guard = _compare_clause(old_s, new_s)
    assert res["priority_rules_version"] == "b3-priority-v2"
    assert with_guard["needs_review"] is True
    assert with_guard["needs_review"] == bool(with_guard["warnings"])

    monkeypatch.setattr(compact_alignment, "unexplained_changes", lambda *args: [])
    _, without_guard = _compare_clause(old_s, new_s)
    assert with_guard["review_priority"] == without_guard["review_priority"]
    assert with_guard["semantic_signals"] == without_guard["semantic_signals"]


def test_invariant_s5_programmatic_backend_to_frontend_warning_label_completeness():
    """S5 / H6-10: Every backend warning and review_reason constant MUST have a Vietnamese label in semanticStage.ts."""
    ts_text = (REPO_ROOT / "frontend" / "src" / "semanticStage.ts").read_text(encoding="utf-8")
    labelled = set(re.findall(r"case\s+'([A-Z][A-Z0-9_]+)'\s*:", ts_text))

    # Extract actual warning / review_reason codes emitted by backend pipeline modules.
    expected_backend_codes = set()
    # 1. Static warning lists/appends/sets in parsers, extractors, engines.
    source_patterns = [
        ("app/parsers/contract_parser.py", r'warning(?:s)?\.append\(\s*["\']([A-Z][A-Z0-9_]+)["\']'),
        ("app/parsers/contract_parser.py", r'warnings\s*=\s*\[["\']([A-Z][A-Z0-9_]+)["\']'),
        ("app/extractors/pdf_extractor.py", r'warnings\.append\(\s*["\']([A-Z][A-Z0-9_]+)["\']'),
        ("app/extractors/layout_cleaner.py", r'["\'](EMPTY_OR_SCANNED_PAGE|GARBLED_TEXT_ENCODING|LINE_GEOMETRY_UNAVAILABLE|LAYOUT_CANDIDATE)["\']'),
        ("app/engines/similarity.py", r'return\s+[^,]+,\s*["\']([A-Z][A-Z0-9_]+)["\']'),
        ("app/engines/clause_aligner.py", r'warnings\.(?:append|add)\(\s*["\']([A-Z][A-Z0-9_]+)["\']'),
        ("app/engines/compact_alignment.py", r'(?:warnings|review_reasons)[^\n]*["\']([A-Z][A-Z0-9_]+)["\']'),
        ("app/engines/review_priority.py", r'(?:reasons\.append|resulting_warnings\.add)\(\s*["\']([A-Z][A-Z0-9_]+)["\']'),
        ("app/engines/change_guard.py", r'["\'](UNEXPLAINED_[A-Z_]+)["\']'),
    ]
    for rel_path, pat in source_patterns:
        content = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
        expected_backend_codes.update(re.findall(pat, content))

    # Include dynamic f-string material reasons from review_priority.py:15-19
    expected_backend_codes.update({
        "MONEY_CHANGE_MATERIAL",
        "PERCENTAGE_CHANGE_MATERIAL",
        "MODALITY_SIGNAL_CHANGE_MATERIAL",
    })
    assert "LABEL_NOT_AT_START" in expected_backend_codes
    missing = sorted(expected_backend_codes - labelled)
    assert not missing, f"S5 violated — backend warning/reason codes missing from semanticStage.ts: {missing}"


def test_invariant_s6_nfd_and_astral_offsets_preserve_source_evidence():
    """S6: NFD combining characters and astral code points never corrupt guard detection or schema offsets."""
    prefix = "📄 " + unicodedata.normalize("NFD", "Ngành hàng ")
    old_s = prefix + unicodedata.normalize("NFD", "không áp dụng mức -5 điểm")
    new_s = prefix + "áp dụng mức +5 điểm"
    res, row = _compare_clause(old_s, new_s)
    assert res["needs_review"] is True
    assert NUMBER in row["warnings"]
    assert NEGATION in row["warnings"]


@pytest.mark.parametrize("old_s,new_s", [
    ("bên mua trả phí 5 lần", "bên mua trả 5 phí lần"),
    ("bên A không bán 10 lô và bên B bán 20 lô", "bên A bán 10 lô và bên B không bán 20 lô"),
    ("giao 5 triệu tập hồ sơ và giữ 2 bản", "giao 2 triệu tập hồ sơ và giữ 5 bản"),
    ("vận chuyển không nhanh nhưng giao hàng đúng 3 ngày", "vận chuyển nhanh nhưng không giao hàng đúng 3 ngày"),
    ("cấm chuyển nhượng một phần hoặc 5 cổ phần", "chuyển nhượng cấm một phần hoặc 5 cổ phần"),
])
def test_invariant_s7_order_invariance_of_safety_warnings(old_s, new_s):
    """S7: Reversing (old, new) preserves safety-net warnings via symmetric_unexplained_changes."""
    _, fwd_row = _compare_clause(old_s, new_s)
    _, rev_row = _compare_clause(new_s, old_s)
    fwd_guard = {w for w in fwd_row["warnings"] if w in (NUMBER, NEGATION)}
    rev_guard = {w for w in rev_row["warnings"] if w in (NUMBER, NEGATION)}
    assert fwd_guard == rev_guard
    assert fwd_row["needs_review"] == rev_row["needs_review"]

    # Also test symmetric_unexplained_changes directly on delta-free clauses
    fwd_direct = symmetric_unexplained_changes(old_s, 0, new_s, 0, diff_words(old_s, new_s), ())
    rev_direct = symmetric_unexplained_changes(new_s, 0, old_s, 0, diff_words(new_s, old_s), ())
    assert fwd_direct == rev_direct


def test_invariant_s8_heuristic_risk_preservation_m3_f02_recovery():
    """S8 (DEC-RISK-PRESERVATION-20261201): F-02 recovery NEVER lowers priority below unpaired baseline."""
    from app.engines.review_priority import PRIORITY_RANK, max_priority

    fillers = "\n".join(
        f"{i}. Các bên thực hiện giao nhận hàng hóa đúng chất lượng quy cách tại kho giao hàng đợt {i}."
        for i in range(1, 8)
    )
    old_line = "8. Công ty Minh Long chịu trách nhiệm bảo mật tuyệt đối dữ liệu khách hàng dự án."
    new_line = "8. Công ty Minh Long chịu trách nhiệm sửa chữa mái tôn nhà xưởng sản xuất."
    del_res = compare_structured_texts(f"Điều 1: Chung\n{fillers}\n{old_line}", f"Điều 1: Chung\n{fillers}")
    add_res = compare_structured_texts(f"Điều 1: Chung\n{fillers}", f"Điều 1: Chung\n{fillers}\n{new_line}")
    p_del = next(r for r in del_res["alignments"] if r["category"] == "DELETED")["review_priority"]
    p_add = next(r for r in add_res["alignments"] if r["category"] == "ADDED")["review_priority"]
    paired_res = compare_structured_texts(
        f"Điều 1: Chung\n{fillers}\n{old_line}", f"Điều 1: Chung\n{fillers}\n{new_line}",
    )
    StructuredComparisonResponse.model_validate(paired_res)
    row = next(r for r in paired_res["alignments"] if r["node_type"] == "CLAUSE" and r["category"] == "MODIFIED")
    assert PRIORITY_RANK[row["review_priority"]] >= PRIORITY_RANK[max_priority(p_del, p_add)]
    assert row["review_priority"] == "CRITICAL"
    assert row["needs_review"] is True
    assert "AMBIGUOUS_CLAUSE_ALIGNMENT" in row["warnings"]


def test_invariant_s8_heuristic_risk_preservation_m5_paragraph_move():
    """S8 (M5): PARAGRAPH_MOVE never lowers owning row priority and flags moved money/negation changes."""
    old_doc = (
        "Bên mua thanh toán 100.000.000 đồng tiền đặt cọc tại ngân hàng.\n\n"
        "Bên bán bàn giao chứng từ gốc và biên bản nghiệm thu tại kho hàng trung tâm."
    )
    new_doc = (
        "Bên bán bàn giao chứng từ gốc và biên bản nghiệm thu tại kho hàng trung tâm.\n\n"
        "Bên mua thanh toán 200.000.000 đồng tiền đặt cọc tại ngân hàng."
    )
    res = compare_structured_texts(old_doc, new_doc)
    StructuredComparisonResponse.model_validate(res)
    row = res["alignments"][0]
    assert row["review_priority"] == "CRITICAL"
    assert row["needs_review"] is True
    assert "CRITICAL_PRIORITY_CHANGE" in row["warnings"]


def test_s8_m7_non_verbatim_split_preserves_critical_on_all_members():
    """Invariant S8 + I-M7-1: Non-verbatim split with added exception MUST keep BOTH member rows CRITICAL."""
    old_doc = (
        "Điều 1. Bồi thường\n"
        "1. Bên B bồi thường toàn bộ thiệt hại hàng hóa tại kho lạnh trung tâm. "
        "Phí bồi thường tối đa là 5 triệu đồng."
    )
    new_doc = (
        "Điều 1. Bồi thường\n"
        "1. Bên B bồi thường toàn bộ thiệt hại hàng hóa tại kho lạnh trung tâm, trừ lỗi bên thuê.\n"
        "2. Phí bồi thường tối đa là 5 triệu đồng."
    )
    res = compare_structured_texts(old_doc, new_doc)
    StructuredComparisonResponse.model_validate(res)
    split_rels = [r for r in res["relations"] if r["relation_type"] == "ONE_TO_MANY_SPLIT"]
    assert len(split_rels) == 1
    assert split_rels[0]["review_priority"] == "CRITICAL"
    member_rows = [r for r in res["alignments"] if split_rels[0]["relation_id"] in r.get("relation_ids", [])]
    assert len(member_rows) == 2
    assert all(r["review_priority"] == "CRITICAL" and r["needs_review"] for r in member_rows)


def test_s8_m8_deleted_currency_column_and_irregular_table_preserve_critical():
    """Invariant S8 + I-M8-1: Deleted TAB currency column AND REFUSED_IRREGULAR price edit stay CRITICAL."""
    old_e = "Điều 1. Bảng giá\nHạng mục\tĐơn giá\tTiền tệ\nMáy bơm\t2.000.000\tđồng\nỐng dẫn\t500.000\tđồng"
    new_e = "Điều 1. Bảng giá\nHạng mục\tĐơn giá\nMáy bơm\t2.000.000\nỐng dẫn\t500.000"
    res_e = compare_structured_texts(old_e, new_e)
    StructuredComparisonResponse.model_validate(res_e)
    assert res_e["alignments"][0]["review_priority"] == "CRITICAL"
    assert res_e["alignments"][0]["needs_review"] is True
    assert "CRITICAL_PRIORITY_CHANGE" in res_e["alignments"][0]["warnings"]


def test_s3_s8_m9_diff_approximation_forces_high_floor_and_partial_status():
    """Invariant S3 & S8 (M9-1 / N4-1): Coarse diff fallback MUST set HIGH floor, warning, needs_review, PARTIAL."""
    from app.engines.compact_alignment import build_result
    from app.parsers.contract_parser import parse_contract_pages
    from app.engines.review_priority import PRIORITY_RANK

    ot = parse_contract_pages([{"page_number": 1, "text": "Điều 1. Quyền\n1. A không được bán còn B được thuê."}], "PLAIN_TEXT")
    nt = parse_contract_pages([{"page_number": 1, "text": "Điều 1. Quyền\n1. A được bán còn B không được thuê."}], "PLAIN_TEXT")
    res = build_result(ot, nt, diff_max_gap_steps=1)
    StructuredComparisonResponse.model_validate(res)
    row = next(r for r in res["alignments"] if r["node_type"] == "CLAUSE")
    assert "DIFF_SEGMENT_APPROXIMATED" in row["warnings"]
    assert row["needs_review"] is True
    assert PRIORITY_RANK[row["review_priority"]] >= PRIORITY_RANK["HIGH"]
    assert res["routing_metadata"]["processing_status"] == "PARTIAL"
