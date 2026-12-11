"""M3-ALIGN verification suite: single-pass F-02 + F-19, S8 priority monotonicity, F-22, F-03A/C, F-08, F-10."""

import random

import pytest

from app.core.jobs import compare_structured_texts
from app.engines import clause_aligner as aligner
from app.engines.alignment_budget import AlignmentBudget
from app.engines.assignment import solve_assignment
from app.engines.entity_delta import pair_entities
from app.engines.entity_extractor import extract_entities
from app.engines.review_priority import PRIORITY_RANK, classify_pair, max_priority
from app.engines.similarity import MAX_TITLE_LEVENSHTEIN_WORK, position_similarity, title_similarity
from app.parsers.contract_parser import parse_contract_text
from app.schemas.alignment import StructuredComparisonResponse
from experiments.reference_labels import assignment_objective, assignment_oracle


def _compare(old: str, new: str) -> dict:
    res = compare_structured_texts(old, new)
    StructuredComparisonResponse.model_validate(res)
    return res


def _single_pass_bruteforce_2x2(u1v1, u2v2, u1v2, u2v1, alpha=0.25, tau=0.40):
    options = [
        ([], 0.0),
        ([(0, 0)], (u1v1 - alpha) if u1v1 >= tau else -1e9),
        ([(0, 1)], (u1v2 - alpha) if u1v2 >= tau else -1e9),
        ([(1, 0)], (u2v1 - alpha) if u2v1 >= tau else -1e9),
        ([(1, 1)], (u2v2 - alpha) if u2v2 >= tau else -1e9),
        ([(0, 0), (1, 1)], (u1v1 - alpha + u2v2 - alpha) if (u1v1 >= tau and u2v2 >= tau) else -1e9),
        ([(0, 1), (1, 0)], (u1v2 - alpha + u2v1 - alpha) if (u1v2 >= tau and u2v1 >= tau) else -1e9),
    ]
    return max(options, key=lambda item: item[1])[0]


def test_single_pass_recovery_objective_m3_1_and_cross_parent():
    # M3-1: u1v1=.59, u2v2=.59, u1v2=.61, u2v1=.05 -> (0,0),(1,1) beats single (0,1)
    m1 = [[0.59, 0.61], [None, 0.59]]
    assert solve_assignment(m1, threshold=0.40, alpha=0.25) == [(0, 0), (1, 1)]
    assert _single_pass_bruteforce_2x2(0.59, 0.59, 0.61, 0.05) == [(0, 0), (1, 1)]

    # Cross-parent 0.70 beats two weak 0.40 local pairs: 0.70-0.25=0.45 > (0.40-0.25)*2=0.30
    m2 = [[0.40, 0.70], [None, 0.40]]
    assert solve_assignment(m2, threshold=0.40, alpha=0.25) == [(0, 1)]
    assert _single_pass_bruteforce_2x2(0.40, 0.40, 0.70, 0.05) == [(0, 1)]

    # audit_p02 F-02: s_local=0.4241 > 0.25 -> matched
    assert solve_assignment([[0.4241]], threshold=0.40, alpha=0.25) == [(0, 0)]

    # Brute-force oracle across 200 random 2x2 and 3x3 recovery matrices with alpha=0.25
    rng = random.Random(20261202)
    for _ in range(200):
        m, n = rng.randint(2, 3), rng.randint(2, 3)
        mat = [
            [rng.choice([None, 0.40, 0.45, 0.55, 0.59, 0.61, 0.70, 0.85]) for _ in range(n)]
            for _ in range(m)
        ]
        actual = solve_assignment(mat, threshold=0.40, alpha=0.25)
        expected = assignment_oracle(mat, threshold=0.40, alpha=0.25)
        assert assignment_objective(mat, actual, alpha=0.25) == assignment_objective(mat, expected, alpha=0.25)


def test_audit_f02_heavily_edited_clause_recovers_as_modified_critical():
    old = "Điều 1. Thanh toán\n1. Bên mua thanh toán 100.000.000 đồng tiền mặt tại văn phòng Hà Nội."
    new = "Điều 1. Thanh toán\n1. Bên mua thanh toán 150.000.000 đồng chuyển khoản qua ngân hàng Vietcombank."
    raw_rows = aligner.align_documents(parse_contract_text(old)["nodes"], parse_contract_text(new)["nodes"])
    clause_raw = next(r for r in raw_rows if r["node_type"] == "CLAUSE")
    assert clause_raw.get("_via_recovery_gate") is True
    assert clause_raw["category"] == "MODIFIED"

    res = _compare(old, new)
    clause = next(r for r in res["alignments"] if r["node_type"] == "CLAUSE")
    assert clause["category"] == "MODIFIED"
    assert clause["review_priority"] == "CRITICAL"
    assert clause["needs_review"] is True
    assert "AMBIGUOUS_CLAUSE_ALIGNMENT" in clause["warnings"]
    assert "_via_recovery_gate" not in clause


def test_s8_priority_monotonicity_on_gate_admitted_multi_clause_corpus():
    """R4-M3-1 & N5-1: Multi-clause corpus with repeated-wording fillers so median_idf is genuinely exercised."""
    fillers = [
        f"{i}. Các bên thực hiện giao nhận hàng hóa đúng chất lượng quy cách tại kho giao hàng đợt {i}."
        for i in range(1, 8)
    ]
    filler_block = "\n".join(fillers)

    # Case 1: Party-name pair WITH modality ("Công ty Minh Long chịu trách nhiệm bảo mật..." vs "...sửa chữa mái...")
    old_c1 = "8. Công ty Minh Long chịu trách nhiệm bảo mật tuyệt đối dữ liệu khách hàng dự án."
    new_c1 = "8. Công ty Minh Long chịu trách nhiệm sửa chữa mái tôn nhà xưởng sản xuất."

    # Case 2: Party-name pair WITH modality ("Nhà thầu phụ cam kết...")
    old_c2 = "8. Nhà thầu phụ Hoàng Gia cam kết mua bảo hiểm tai nạn lao động bắt buộc."
    new_c2 = "8. Nhà thầu phụ Hoàng Gia cam kết dọn vệ sinh hành lang khu vực thi công."

    # Case 3: Non-modality / non-money party-name pair (unpaired baseline = HIGH)
    old_c3 = "8. Công ty Minh Long lưu trữ hồ sơ kỹ thuật dự án."
    new_c3 = "8. Công ty Minh Long sơn sửa hàng rào bãi đỗ xe."

    # Case 4: Equal-amount unrelated pair (unpaired baseline = CRITICAL)
    old_c4 = "8. Công ty Minh Long đặt cọc 5.000.000 đồng bảo lãnh hồ sơ kỹ thuật."
    new_c4 = "8. Công ty Minh Long thanh toán 5.000.000 đồng tiền thuê bãi đỗ xe."

    cases = [
        (old_c1, new_c1, "CRITICAL"),
        (old_c2, new_c2, "CRITICAL"),
        (old_c3, new_c3, "HIGH"),
        (old_c4, new_c4, "CRITICAL"),
    ]
    for old_line, new_line, expected_min_prio in cases:
        old_doc = f"Điều 1: Quy định chung\n{filler_block}\n{old_line}"
        new_doc = f"Điều 1: Quy định chung\n{filler_block}\n{new_line}"
        # Explicitly assert gate admission (N5-1)
        raw = aligner.align_documents(parse_contract_text(old_doc)["nodes"], parse_contract_text(new_doc)["nodes"])
        admitted = [r for r in raw if r.get("_via_recovery_gate") is True]
        assert len(admitted) == 1, f"Expected F-02 recovery gate to admit pair: {old_line} vs {new_line}"

        # Compute ACTUAL production unpaired priorities via pipeline (R4-M3-1)
        del_res = _compare(f"Điều 1: Quy định chung\n{filler_block}\n{old_line}", f"Điều 1: Quy định chung\n{filler_block}")
        add_res = _compare(f"Điều 1: Quy định chung\n{filler_block}", f"Điều 1: Quy định chung\n{filler_block}\n{new_line}")
        p_del = next(r for r in del_res["alignments"] if r["category"] == "DELETED")["review_priority"]
        p_add = next(r for r in add_res["alignments"] if r["category"] == "ADDED")["review_priority"]
        p_unpaired_max = max_priority(p_del, p_add)

        paired_res = _compare(old_doc, new_doc)
        paired_row = next(r for r in paired_res["alignments"] if r["node_type"] == "CLAUSE" and r["category"] == "MODIFIED")
        assert PRIORITY_RANK[paired_row["review_priority"]] >= PRIORITY_RANK[p_unpaired_max]
        assert PRIORITY_RANK[paired_row["review_priority"]] >= PRIORITY_RANK[expected_min_prio]
        assert paired_row["needs_review"] is True
        assert "AMBIGUOUS_CLAUSE_ALIGNMENT" in paired_row["warnings"]

    # Boilerplate-only unrelated clauses MUST stay DELETED + ADDED (not admitted by gate)
    bp_old = f"Điều 1: Quy định chung\n{filler_block}\n8. Bên A chịu trách nhiệm bảo mật thông tin khách hàng."
    bp_new = f"Điều 1: Quy định chung\n{filler_block}\n8. Bên A chịu trách nhiệm sửa chữa mái nhà xưởng."
    bp_res = _compare(bp_old, bp_new)
    bp_cats = {r["category"] for r in bp_res["alignments"] if r["node_type"] == "CLAUSE" and r["category"] != "UNCHANGED"}
    assert bp_cats == {"DELETED", "ADDED"}


def test_single_scale_second_best_gap_m3_4():
    """M3-4: Recovery rows compute second_best_gap strictly on the single unified recovery scale."""
    old = (
        "Điều 1. Thanh toán\n"
        "1. Bên mua thanh toán 100.000.000 đồng tiền mặt tại văn phòng Hà Nội.\n"
        "2. Bên mua thanh toán 100.000.000 đồng tiền mặt tại chi nhánh Đà Nẵng."
    )
    new = (
        "Điều 1. Thanh toán\n"
        "1. Bên mua thanh toán 150.000.000 đồng chuyển khoản qua ngân hàng Vietcombank."
    )
    res = _compare(old, new)
    for row in res["alignments"]:
        if row["old_node_id"] and row["new_node_id"] and row["alternative_candidates"]:
            runner_up = row["alternative_candidates"][0]["score"]
            expected_gap = max(0.0, row["similarity_score"] - runner_up)
            assert abs(row["second_best_gap"] - expected_gap) < 1e-12


def test_f19_five_mode_matrix_370_layouts_and_float_tie_sweep():
    """Mandatory 5-mode F-02 + F-19 matrix: zero crossings across audit F-19, n=3 duplicates, 370 layouts, 636+ float ties."""
    # Mode 1 & 4: audit_p02 F-19 shifted duplicate edited clauses
    f19_old = (
        "Điều 1. Nội dung\n"
        "1. Phần mở đầu sẽ bị xóa hoàn toàn khỏi hợp đồng.\n"
        "2. Bên A bảo mật toàn bộ thông tin kỹ thuật của dự án.\n"
        "3. Bên A bảo mật toàn bộ thông tin kỹ thuật của dự án."
    )
    f19_new = (
        "Điều 1. Nội dung\n"
        "1. Bên A bảo mật toàn bộ thông tin tài chính của dự án.\n"
        "2. Bên A bảo mật toàn bộ thông tin tài chính của dự án.\n"
        "3. Phần kết thúc được bổ sung mới hoàn toàn vào hợp đồng."
    )
    res = _compare(f19_old, f19_new)
    paired_clauses = [r for r in res["alignments"] if r["node_type"] == "CLAUSE" and r["old_node_id"] and r["new_node_id"]]
    assert len(paired_clauses) == 2
    assert all(r["category"] == "MODIFIED" for r in paired_clauses)
    assert [(r["old_node_id"], r["new_node_id"]) for r in paired_clauses] == [("n0003", "n0002"), ("n0004", "n0003")]

    # Mode 4b: n=3 shifted duplicate edited clauses (lex >= 0.60)
    old3 = (
        "Điều 1. Quy định\n"
        "1. Phần mở đầu sẽ bị loại bỏ hoàn toàn khỏi văn bản.\n"
        "2. Bên A bảo mật toàn bộ thông tin kỹ thuật của dự án xây dựng.\n"
        "3. Bên A bảo mật toàn bộ thông tin kỹ thuật của dự án xây dựng.\n"
        "4. Bên A bảo mật toàn bộ thông tin kỹ thuật của dự án xây dựng."
    )
    new3 = (
        "Điều 1. Quy định\n"
        "1. Bên A bảo mật toàn bộ thông tin tài chính của dự án xây dựng.\n"
        "2. Bên A bảo mật toàn bộ thông tin tài chính của dự án xây dựng.\n"
        "3. Bên A bảo mật toàn bộ thông tin tài chính của dự án xây dựng.\n"
        "4. Phần kết thúc mới được bổ sung hoàn toàn vào văn bản."
    )
    res3 = _compare(old3, new3)
    p3 = [r for r in res3["alignments"] if r["node_type"] == "CLAUSE" and r["old_node_id"] and r["new_node_id"]]
    assert len(p3) == 3
    assert all(r["category"] == "MODIFIED" for r in p3)
    old_idx = [int(r["old_node_id"][1:]) for r in p3]
    new_idx = [int(r["new_node_id"][1:]) for r in p3]
    assert old_idx == sorted(old_idx) and new_idx == sorted(new_idx)

    # Mode 4c: n=3 shifted duplicate heavily edited clauses admitted via F-02 recovery gate (lex < 0.60)
    old3_gate = (
        "Điều 1. Quy định\n"
        "1. Phần mở đầu sẽ bị loại bỏ khỏi văn bản.\n"
        "2. Công ty Alpha thanh toán 100.000.000 đồng tiền mặt tại văn phòng Hà Nội.\n"
        "3. Công ty Alpha thanh toán 100.000.000 đồng tiền mặt tại văn phòng Hà Nội.\n"
        "4. Công ty Alpha thanh toán 100.000.000 đồng tiền mặt tại văn phòng Hà Nội."
    )
    new3_gate = (
        "Điều 1. Quy định\n"
        "1. Công ty Alpha thanh toán 150.000.000 đồng chuyển khoản ngân hàng Vietcombank.\n"
        "2. Công ty Alpha thanh toán 150.000.000 đồng chuyển khoản ngân hàng Vietcombank.\n"
        "3. Công ty Alpha thanh toán 150.000.000 đồng chuyển khoản ngân hàng Vietcombank.\n"
        "4. Phần kết thúc mới được bổ sung vào văn bản."
    )
    res3g = _compare(old3_gate, new3_gate)
    p3g = [r for r in res3g["alignments"] if r["node_type"] == "CLAUSE" and r["old_node_id"] and r["new_node_id"]]
    assert len(p3g) == 3
    assert all(r["category"] == "MODIFIED" and r["review_priority"] == "CRITICAL" for r in p3g)
    assert [int(r["old_node_id"][1:]) for r in p3g] == [3, 4, 5]
    assert [int(r["new_node_id"][1:]) for r in p3g] == [2, 3, 4]

    # Mode 5a: 370-layout shifted-duplicate sweep (exact L2^2 + position_similarity)
    layouts_tested = 0
    crossings = 0
    for m in range(3, 9):
        for n in range(3, 9):
            for k in (2, 3):
                if k > min(m, n):
                    continue
                for off_i in range(0, m - k + 1):
                    for off_j in range(0, n - k + 1):
                        if layouts_tested >= 370:
                            break
                        layouts_tested += 1
                        lex_val = 0.6761533403549089
                        mat = [
                            [(0.65 * lex_val + 0.10 * position_similarity(off_i + r, m, off_j + c, n)) / 0.75 for c in range(k)]
                            for r in range(k)
                        ]
                        pairs = solve_assignment(
                            mat,
                            threshold=0.40,
                            alpha=0.0,
                            old_pos=[off_i + r for r in range(k)],
                            new_pos=[off_j + c for c in range(k)],
                            scope=(m, n),
                        )
                        if pairs != [(r, r) for r in range(k)]:
                            crossings += 1
    assert layouts_tested == 370
    assert crossings == 0

    # Mode 5b: 640 float-tie matrices (incl. 0.5e-9 quantization midpoint straddles and 1e-16 noise)
    rng = random.Random(1919)
    float_crossings = 0
    for idx in range(640):
        m = rng.randint(4, 12)
        n = rng.randint(4, 12)
        k = rng.randint(2, min(4, m, n))
        old_p = sorted(rng.sample(range(m), k))
        new_p = sorted(rng.sample(range(n), k))
        base_score = 0.5 + (idx % 40) * 0.01 + (5e-10 if idx % 2 == 0 else 0.0)
        mat = [
            [base_score + rng.choice([-1e-16, 0.0, 1e-16]) for _ in range(k)]
            for _ in range(k)
        ]
        pairs = solve_assignment(mat, threshold=0.40, alpha=0.0, old_pos=old_p, new_pos=new_p, scope=(m, n))
        if pairs != [(r, r) for r in range(k)]:
            float_crossings += 1
    assert float_crossings == 0


def test_f22_long_inline_article_title_stays_bounded():
    long_chunk = "Bên mua thanh toán theo hợp đồng. "
    old = "Điều 1. " + long_chunk * 70
    new = "Điều 1. " + long_chunk * 69 + "Bên mua thanh toán theo phụ lục."
    assert len(old) > 2000
    assert len(old) * len(new) > MAX_TITLE_LEVENSHTEIN_WORK
    budget = AlignmentBudget()
    old_nodes = parse_contract_text(old)["nodes"]
    new_nodes = parse_contract_text(new)["nodes"]
    rows = aligner.align_documents(old_nodes, new_nodes, budget=budget)
    # Vectorization charges 4*(len_old + len_new) ~= 19k; title scoring itself is O(len_a + len_b) < 10k (vs 5.76M!)
    vec_work = 4 * (len(old_nodes[0]["own_text"]) + len(new_nodes[0]["own_text"]))
    assert budget.used["score_work"] - vec_work < 10_000
    assert budget.used["score_work"] < 30_000
    assert rows[0]["category"] == "MODIFIED"
    assert "ARTICLE_TITLE_UNRESOLVED" not in rows[0]["warnings"]
    assert 0.0 < title_similarity(old, new) < 1.0


def test_f03a_cross_article_and_table_verbatim_move_never_downgraded():
    # Cross-article verbatim MOVED stays HIGH (never downgraded to MEDIUM)
    res_cross = classify_pair("MOVED", "CLAUSE", True, ["CROSS_ARTICLE_CLAUSE_MOVE"], [], [], [], parent_status="CHANGED")
    assert res_cross["review_priority"] == "HIGH"
    assert "VERBATIM_MOVE" in res_cross["review_reasons"]
    assert "TEXT_EDIT" not in res_cross["semantic_signals"]

    # TABLE verbatim MOVED stays HIGH
    res_table = classify_pair("MOVED", "TABLE", False, [], [], [], [])
    assert res_table["review_priority"] == "HIGH"

    # AMBIGUOUS_ENTITY verbatim MOVED stays HIGH
    amb_ent = [{"signal_type": "MONEY", "is_ambiguous": True, "evidence_scope": "EXPLICIT"}]
    res_amb = classify_pair("MOVED", "CLAUSE", False, [], [], amb_ent, amb_ent)
    assert res_amb["review_priority"] == "HIGH"

    # Ordinary intra-article verbatim MOVED stays MEDIUM
    res_plain = classify_pair("MOVED", "CLAUSE", False, [], [], [], [])
    assert res_plain["review_priority"] == "MEDIUM"
    assert "VERBATIM_MOVE" in res_plain["review_reasons"]


def test_f03c_formatting_only_never_masks_substantive_or_polarity_edits():
    # Substantive prose rewrite + formatting-only money change MUST NOT drop to LOW
    old = "Điều 1: Giao nhận\n1. Bên A giao hàng tại kho Hà Nội với giá trị hợp đồng 100.000.000 đồng."
    new = "Điều 1: Giao nhận\n1. Bên A giao hàng tại cảng Hải Phòng với giá trị hợp đồng 100.000.000 VND."
    res = _compare(old, new)
    clause = next(r for r in res["alignments"] if r["node_type"] == "CLAUSE")
    assert clause["review_priority"] == "MEDIUM"
    assert "CONTENT_MODIFIED" in clause["change_types"]

    # Polarity-unsafe accounting paren edit MUST stay MEDIUM + CONTENT_MODIFIED + UNEXPLAINED_NUMBER_CHANGE
    pol_old = "Điều 1: Công nợ\n1. Số dư công nợ ký quỹ kỳ này là (5 triệu đồng) theo biên bản đối chiếu."
    pol_new = "Điều 1: Công nợ\n1. Số dư công nợ ký quỹ kỳ này là 5 triệu VND theo biên bản đối chiếu."
    pol_res = _compare(pol_old, pol_new)
    pol_clause = next(r for r in pol_res["alignments"] if r["node_type"] == "CLAUSE")
    assert pol_clause["review_priority"] == "MEDIUM"
    assert "CONTENT_MODIFIED" in pol_clause["change_types"]
    assert "UNEXPLAINED_NUMBER_CHANGE" in pol_clause["warnings"]

    # Pure formatting-only with benign trailing period IS LOW + FORMAT_CHANGED
    fmt_old = "Điều 1: Thanh toán\n1. Giá trị hợp đồng là 100.000.000 đồng."
    fmt_new = "Điều 1: Thanh toán\n1. Giá trị hợp đồng là 100.000.000 VND."
    fmt_res = _compare(fmt_old, fmt_new)
    fmt_clause = next(r for r in fmt_res["alignments"] if r["node_type"] == "CLAUSE")
    assert fmt_clause["review_priority"] == "LOW"
    assert fmt_clause["change_types"] == ["FORMAT_CHANGED"]


def test_f08_percentage_context_abbreviations_wraps_and_no_sentence_leak():
    # Sentence leak regression (audit_p02 F-08)
    old = "Điều 1. Phạt 8% trên phần vi phạm. Bên A báo khi gửi văn bản."
    new = "Điều 1. Phạt 8% trên phần vi phạm. Bên A báo khi gửi email."
    res = _compare(old, new)
    art = res["alignments"][0]
    assert art["review_priority"] == "MEDIUM"
    assert art["entity_deltas"] == []

    # Vietnamese abbreviations (case-insensitive TP., Tp., Q. 1, P. Bến Nghé) + re-wrap
    node_abbrev = {"node_id": "n1", "own_text": "Phạt 8% trên TP. Hồ Chí Minh tại Q. 1 và P. Bến Nghé. Bên A báo khi gửi."}
    pct1 = next(e for e in extract_entities(node_abbrev) if e["signal_type"] == "PERCENTAGE")
    assert pct1["percentage_base"] == "TP. Hồ Chí Minh tại Q. 1 và P. Bến Nghé"
    assert pct1["percentage_trigger"] is None

    node_mixed = {"node_id": "n2", "own_text": "Phạt 8% trên Tp. Hồ Chí Minh, tối đa 10%. Bên A khi chậm."}
    pct2 = next(e for e in extract_entities(node_mixed) if e["signal_type"] == "PERCENTAGE")
    assert pct2["percentage_base"] == "Tp. Hồ Chí Minh"
    assert pct2["percentage_cap"] == "10%"
    assert pct2["percentage_trigger"] is None

    node_wrap = {"node_id": "n3", "own_text": "Phạt 8% trên\nphần\nvi phạm.\nBên A khi nộp hồ sơ."}
    pct3 = next(e for e in extract_entities(node_wrap) if e["signal_type"] == "PERCENTAGE")
    assert pct3["percentage_base"] == "phần vi phạm"
    assert pct3["percentage_trigger"] is None

    # Preceding sentence does not leak into before-window trigger
    node_prev = {"node_id": "n4", "own_text": "Khi chậm 5 ngày. Phạt 8% trên tổng giá trị."}
    pct4 = next(e for e in extract_entities(node_prev) if e["signal_type"] == "PERCENTAGE")
    assert pct4["percentage_trigger"] is None


def test_f10_inherited_modality_respects_ben_phai_guard_and_does_not_charge_child_cap():
    # Parent with "bên phải" (party noun, NOT modality) must NOT pass bogus OBLIGATION to child
    parent_party = {"node_id": "art1", "own_text": "Điều 1. Quyền lợi của bên phải trong giao dịch."}
    child = {"node_id": "cl1", "own_text": "1. Giao hàng tại kho trung tâm."}
    ents = extract_entities(child, parent_party)
    assert not any(e["signal_type"] == "MODALITY" for e in ents)

    # Inherited modality does NOT trigger MAX_B3_ENTITIES_PER_NODE cap when child is at cap
    parent_obl = {"node_id": "art2", "own_text": "Điều 1. Bên A cam kết thực hiện đầy đủ."}
    child_at_cap = {"node_id": "cl2", "own_text": "1. Thanh toán 100 USD và 200 USD."}
    ents_cap = extract_entities(child_at_cap, parent_obl, max_entities=2)
    assert len(ents_cap) == 3
    inherited = [e for e in ents_cap if e.get("evidence_scope") == "INHERITED"]
    assert len(inherited) == 1
    assert inherited[0]["modality_group"] == "OBLIGATION"
    assert inherited[0]["char_start"] == 0 and inherited[0]["char_end"] == 0
    assert inherited[0]["context_source_node_id"] == "art2"
