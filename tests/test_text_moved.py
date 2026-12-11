"""Tests for Part D: additive moved_text links and TEXT_MOVED_ELSEWHERE warning/reason."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import time

from app.core import config
from app.core.jobs import compare_structured_texts
from app.engines.alignment_budget import AlignmentBudget
from app.engines.compact_alignment import build_result
from app.parsers.contract_parser import parse_contract_pages
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response


REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_ten_chapter_probe_doc() -> str:
    """Construct a 10-chapter Vietnamese contract matching experiments/blitz/edge_probe.py's doc() structure:
    chapters with restarting article numbers, X.Y. sub-clauses, VNĐ amounts, and không/phải obligations."""
    chapters = [
        (
            "Cung cấp vật tư cơ điện",
            [
                ("Phạm vi cung ứng", [
                    "1.1. Bên B phải cung cấp toàn bộ tủ bảng điện hạ thế mới một trăm phần trăm theo thiết kế.",
                    "1.2. Tổng giá trị tạm ứng đợt đầu là 150.000.000 VNĐ chuyển khoản qua ngân hàng thương mại.",
                ]),
                ("Kiểm tra xuất xưởng", [
                    "2.1. Bên B không được tự ý thay đổi chủng loại aptomat khi chưa có chấp thuận bằng văn bản.",
                    "2.2. Biên bản thử nghiệm cách điện cao áp được lập thành bốn bản gốc có giá trị pháp lý ngang nhau.",
                ]),
            ],
        ),
        (
            "Thi công đường ống cấp nước",
            [
                ("Đào rãnh và lắp ống", [
                    "1.1. Độ sâu chôn ống gang dẻo dưới mặt đường nội bộ tối thiểu đạt một phẩy hai mét.",
                    "1.2. Chi phí hoàn trả mặt đường nhựa nóng là 85.500.000 VNĐ đã bao gồm thuế giá trị gia tăng.",
                ]),
                ("Thử áp lực tuyến ống", [
                    "2.1. Áp suất thử thủy lực toàn tuyến ống nhánh đạt mười sáu bar liên tục trong hai giờ đồng hồ.",
                    "2.2. Nhà thầu phải bố trí đồng hồ đo áp suất đã hiệu chuẩn hợp lệ tại hai đầu đoạn ống thử.",
                ]),
            ],
        ),
        (
            "Hệ thống thông gió tầng hầm",
            [
                ("Lắp đặt quạt hút khói", [
                    "1.1. Quạt hướng trục chịu nhiệt ba trăm độ C hoạt động liên tục tối thiểu hai giờ khi có sự cố.",
                    "1.2. Toàn bộ giá treo quạt hút khói sử dụng lò xo giảm chấn chuyên dụng chống truyền rung lên sàn bê tông.",
                ]),
                ("Ống gió và van chặn lửa", [
                    "2.1. Mối ghép bích ống gió tôn tráng kẽm được làm kín bằng gioăng cao su chống cháy chuyên dụng.",
                    "2.2. Van chặn lửa gắn cầu chì nhiệt bảy mươi hai độ C tự động đóng kín khi nhiệt độ vượt ngưỡng.",
                ]),
            ],
        ),
        (
            "Trạm biến áp phân phối",
            [
                ("Máy biến áp khô", [
                    "1.1. Máy biến áp khô đúc nhựa epoxy công suất một nghìn kVA lắp đặt trong phòng kỹ thuật tầng một.",
                    "1.2. Cảm biến nhiệt độ cuộn dây ba pha kết nối trực tiếp về bộ điều khiển cảnh báo quá nhiệt tự động.",
                ]),
                ("Hệ thống nối đất an toàn", [
                    "2.1. Điện trở nối đất an toàn trạm biến áp đo ở trạng thái khô ráo không vượt quá bốn ôm.",
                    "2.2. Dây đồng trần tiếp địa liên kết bằng phương pháp hàn hóa nhiệt tại tất cả các đầu cọc thép mạ đồng.",
                ]),
            ],
        ),
        (
            "Phòng cháy và chữa cháy",
            [
                ("Cụm bơm chữa cháy", [
                    "1.1. Cụm bơm cứu hỏa gồm một bơm điện chính một bơm dự phòng diesel và một bơm bù áp tự động.",
                    "1.2. Khoản giữ lại bảo hành hệ thống chữa cháy là 45.000.000 VNĐ trong suốt mười hai tháng vận hành.",
                ]),
                ("Đầu báo khói địa chỉ", [
                    "2.1. Tủ trung tâm báo cháy địa chỉ hiển thị chính xác vị trí từng đầu báo khói quang học trên sơ đồ.",
                    "2.2. Cáp tín hiệu mạch vòng báo cháy sử dụng loại cáp chống nhiễu vỏ chống cháy màu đỏ tiêu chuẩn.",
                ]),
            ],
        ),
        (
            "Chiếu sáng ngoài nhà",
            [
                ("Cột đèn và đèn pha", [
                    "1.1. Cột đèn thép bát giác mạ kẽm nhúng nóng cao tám mét chịu được áp lực gió bão cấp mười hai.",
                    "1.2. Bộ đèn LED chiếu sáng đường nội bộ đạt cấp bảo vệ chống bụi nước tối thiểu tiêu chuẩn IP66.",
                ]),
            ],
        ),
        (
            "Trạm xử lý nước thải",
            [
                ("Thiết bị bể hiếu khí", [
                    "1.1. Máy thổi khí cạn ba thùy trang bị vỏ cách âm đồng bộ bảo đảm độ ồn dưới bảy mươi lăm đề xi ben.",
                    "1.2. Nước thải sau xử lý đạt quy chuẩn môi trường cột A trước khi đấu nối vào mạng thoát nước chung.",
                ]),
            ],
        ),
        (
            "Hệ thống điện nhẹ và camera",
            [
                ("Camera giám sát an ninh", [
                    "1.1. Đầu ghi hình mạng lưu trữ dữ liệu hình ảnh độ phân giải cao liên tục tối thiểu ba mươi ngày đêm.",
                    "1.2. Các camera thân trụ lắp đặt ngoài trời tích hợp hồng ngoại quan sát ban đêm tầm xa năm mươi mét.",
                ]),
            ],
        ),
        (
            "Đào tạo chuyển giao vận hành",
            [
                ("Hướng dẫn kỹ thuật", [
                    "1.1. Bên B tổ chức hai khóa đào tạo vận hành thực tế tại hiện trường cho đội ngũ kỹ thuật viên Bên A.",
                    "1.2. Tài liệu hướng dẫn vận hành và bảo dưỡng định kỳ được bàn giao bằng tiếng Việt kèm bản vẽ hoàn công.",
                ]),
            ],
        ),
        (
            "Điều khoản chung và thanh lý",
            [
                ("Giải quyết tranh chấp", [
                    "1.1. Mọi bất đồng phát sinh được hai bên ưu tiên thương lượng thiện chí trong vòng ba mươi ngày làm việc.",
                    "1.2. Sau khi hoàn tất toàn bộ nghĩa vụ bảo hành hai bên tiến hành ký biên bản thanh lý hợp đồng kinh tế.",
                ]),
            ],
        ),
    ]
    out: list[str] = []
    for ch_idx, (ch_title, articles) in enumerate(chapters, 1):
        out.append(f"Chương {ch_idx}. {ch_title}")
        for art_idx, (art_title, clauses) in enumerate(articles, 1):
            out.append(f"Điều {art_idx}. {art_title}")
            out.extend(clauses)
    return "\n".join(out)


def test_edge_probe_p1_and_m1_clause_moved_into_another_clause():
    """Exact edge_probe.py P1 and M1 construction:
    - P1: one sub-clause popped at src and inserted at dst -> DELETED row and MODIFIED row stay DELETED + MODIFIED
      with unchanged priorities and counts, AND both carry moved_text link + TEXT_MOVED_ELSEWHERE.
    - M1: mixed amount change + clause moved + obligation edit -> only the moved pair gets moved_text."""
    base = _make_ten_chapter_probe_doc()
    lines = base.splitlines()
    idx = [i for i, l in enumerate(lines) if re.match(r"\d+\.\d+\.", l)]
    src, dst = idx[len(idx) // 3], idx[2 * len(idx) // 3]

    # Scenario P1
    mod_p1 = list(lines)
    moved_line = mod_p1.pop(src)
    mod_p1.insert(dst, moved_line)
    res_p1 = compare_structured_texts(base, "\n".join(mod_p1))
    StructuredComparisonResponse.model_validate(res_p1)
    serialize_structured_response(res_p1)

    changed_p1 = [a for a in res_p1["alignments"] if a["category"] != "UNCHANGED"]
    assert len(changed_p1) == 2
    del_row = next(a for a in changed_p1 if a["category"] == "DELETED")
    mod_row = next(a for a in changed_p1 if a["category"] == "MODIFIED")
    # Underlying changes are NEVER hidden
    assert del_row["word_changes"]
    assert any(wc["type"] == "insert" for wc in mod_row["word_changes"])

    old_src_node = next(n for n in res_p1["old_document"]["nodes"] if n["node_id"] == del_row["old_node_id"])
    new_dst_node = next(n for n in res_p1["new_document"]["nodes"] if n["node_id"] == mod_row["new_node_id"])
    expected_link = {
        "from_node_id": del_row["old_node_id"],
        "to_node_id": mod_row["new_node_id"],
        "similarity": 1.0,
        "from_start": 0,
        "from_end": len(moved_line),
        "to_start": new_dst_node["own_text"].index(moved_line),
        "to_end": new_dst_node["own_text"].index(moved_line) + len(moved_line),
    }
    assert old_src_node["own_text"][expected_link["from_start"]:expected_link["from_end"]] == moved_line
    assert del_row["moved_text"] == [expected_link]
    assert mod_row["moved_text"] == [expected_link]
    for r in (del_row, mod_row):
        assert "TEXT_MOVED_ELSEWHERE" in r["warnings"]
        assert "TEXT_MOVED_ELSEWHERE" in r["review_reasons"]
        assert r["needs_review"] is True
    assert "TEXT_MOVED_ELSEWHERE" in res_p1["warnings"]

    # Scenario M1: amount change + clause moved + obligation edit + whitespace noise
    num = next(i for i, l in enumerate(lines) if re.search(r"\d{1,3}(\.\d{3})+ VNĐ", l))
    neg = next(i for i, l in enumerate(lines) if re.search(r"\bkhông\b", l))
    mod_m1 = list(lines)
    mod_m1[num] = re.sub(r"(\d{1,3}(\.\d{3})+) VNĐ", lambda m: m.group(0).replace(m.group(1), "99.999.999"), lines[num], count=1)
    m2 = mod_m1.pop(src)
    mod_m1.insert(min(len(mod_m1) - 1, dst), m2)
    neg_after = next(i for i, l in enumerate(mod_m1) if re.search(r"\bkhông\b", l))
    mod_m1[neg_after] = re.sub(r"\bkhông\b", "", mod_m1[neg_after], count=1)
    noisy_m1 = "\r\n".join(l + "  \t" if i % 7 == 0 else l for i, l in enumerate(mod_m1))

    res_m1 = compare_structured_texts(base, noisy_m1)
    StructuredComparisonResponse.model_validate(res_m1)
    changed_m1 = [a for a in res_m1["alignments"] if a["category"] != "UNCHANGED"]
    assert len(changed_m1) == 4
    linked_m1 = [a for a in res_m1["alignments"] if a.get("moved_text")]
    assert len(linked_m1) == 2
    assert {a["category"] for a in linked_m1} == {"DELETED", "MODIFIED"}
    # Amount-change and negation-change rows still surface CRITICAL / HIGH without false moved_text links
    unlinked_changed = [a for a in changed_m1 if not a.get("moved_text")]
    assert len(unlinked_changed) == 2
    assert any(a["review_priority"] == "CRITICAL" for a in unlinked_changed)
    assert any("NEGATION_CHANGE" in a["warnings"] or "MODALITY_SIGNAL_CHANGE" in a["semantic_signals"] for a in unlinked_changed)


def test_exact_and_slightly_edited_moved_text_to_modified_and_added_nodes():
    """Links both exact and slightly edited (>= high similarity) moved text into either
    an inserted span of a MODIFIED node or an ADDED node, without altering priorities."""
    # 1. Slightly edited clause moved into another clause's body (15 ngày -> 20 ngày)
    old_edit = (
        "Điều 1. Giao nhận hồ sơ\n"
        "1. Bên A kiểm tra danh mục tài liệu kỹ thuật tại văn phòng ban quản lý dự án.\n"
        "2. Nhà thầu phải bàn giao đầy đủ bản gốc chứng chỉ xuất xưởng thiết bị đóng cắt trong vòng 15 ngày làm việc.\n"
        "Điều 2. Nghiệm thu chạy thử\n"
        "1. Hai bên phối hợp lập biên bản kiểm tra thông số vận hành toàn tải tại hiện trường."
    )
    new_edit = (
        "Điều 1. Giao nhận hồ sơ\n"
        "1. Bên A kiểm tra danh mục tài liệu kỹ thuật tại văn phòng ban quản lý dự án.\n"
        "Điều 2. Nghiệm thu chạy thử\n"
        "1. Hai bên phối hợp lập biên bản kiểm tra thông số vận hành toàn tải tại hiện trường. "
        "Nhà thầu phải bàn giao đầy đủ bản gốc chứng chỉ xuất xưởng thiết bị đóng cắt trong vòng 20 ngày làm việc."
    )
    res_edit = compare_structured_texts(old_edit, new_edit)
    StructuredComparisonResponse.model_validate(res_edit)
    del_r = next(r for r in res_edit["alignments"] if r["category"] == "DELETED")
    mod_r = next(r for r in res_edit["alignments"] if r["category"] == "MODIFIED")

    assert len(del_r["moved_text"]) == 1
    link = del_r["moved_text"][0]
    assert link["from_node_id"] == del_r["old_node_id"]
    assert link["to_node_id"] == mod_r["new_node_id"]
    assert 0.85 <= link["similarity"] < 1.0
    assert mod_r["moved_text"] == [link]
    assert "TEXT_MOVED_ELSEWHERE" in del_r["warnings"]
    assert "TEXT_MOVED_ELSEWHERE" in mod_r["warnings"]
    # Priority on DELETED clause with modality "phải" stays CRITICAL, and MODIFIED clause with "phải" stays CRITICAL!
    assert del_r["review_priority"] == "CRITICAL"
    assert mod_r["review_priority"] == "CRITICAL"

    # 2. DELETED clause moved to a distant ADDED node (separated by anchors, slightly edited so Stage 1-3 leaves DELETED + ADDED)
    anchors = "\n".join(
        f"Điều {k}. Quy định chuyên môn thứ {k}\n"
        f"1. Nội dung kỹ thuật riêng biệt của hạng mục độc lập mã số {k * 107} tại công trường xây dựng."
        for k in range(2, 18)
    )
    moved_src = "2. Đơn vị cung ứng lắp đặt cảm biến đo mức siêu âm tự động cho bể chứa nước ngầm trung tâm trong 14 ngày."
    moved_dst = (
        "1. Chủ đầu tư bố trí nguồn điện dự phòng riêng cho tủ tín hiệu điều khiển trung tâm tại phòng trực vận hành, "
        "vận hành liên tục hai mươi bốn giờ và có nhật ký theo dõi tự động hàng ca. "
        "Đơn vị cung ứng lắp đặt cảm biến đo mức siêu âm tự động cho bể chứa nước ngầm trung tâm trong 21 ngày."
    )
    old_added = (
        "Điều 1. Hạng mục cảm biến\n"
        "1. Toàn bộ thiết bị đo lường phải đạt cấp bảo vệ chống ngập nước tiêu chuẩn quốc tế.\n"
        f"{moved_src}\n"
        f"{anchors}"
    )
    new_added = (
        "Điều 1. Hạng mục cảm biến\n"
        "1. Toàn bộ thiết bị đo lường phải đạt cấp bảo vệ chống ngập nước tiêu chuẩn quốc tế.\n"
        f"{anchors}\n"
        "Điều 19. Bổ sung thiết bị đo bể ngầm\n"
        f"{moved_dst}"
    )
    res_added = compare_structured_texts(old_added, new_added)
    StructuredComparisonResponse.model_validate(res_added)
    del_c = next(r for r in res_added["alignments"] if r["category"] == "DELETED" and r["node_type"] == "CLAUSE")
    add_c = next(r for r in res_added["alignments"] if r["category"] == "ADDED" and r["node_type"] == "CLAUSE")
    assert del_c["moved_text"] == [{
        "from_node_id": del_c["old_node_id"],
        "to_node_id": add_c["new_node_id"],
        "similarity": del_c["moved_text"][0]["similarity"],
    }]
    assert 0.85 <= del_c["moved_text"][0]["similarity"] < 1.0
    assert add_c["moved_text"] == del_c["moved_text"]
    assert "TEXT_MOVED_ELSEWHERE" in del_c["warnings"]
    assert "TEXT_MOVED_ELSEWHERE" in add_c["warnings"]


def test_no_link_for_merely_similar_or_repeated_boilerplate_sentences():
    """Must NOT link:
    (a) Repeated verbatim boilerplate sentences appearing across multiple clauses when one copy is deleted and another added,
    (b) Near-identical boilerplate template clauses differing in their specific item/zone identifier,
    (c) Clauses sharing generic legal framing with different substantive obligations."""
    # (a) Verbatim repeated boilerplate sentence present across chapters
    boilerplate = "Hai bên cam kết phối hợp chặt chẽ và thông báo kịp thời bằng văn bản trong suốt quá trình thực hiện."
    old_rep = "\n".join([
        f"Điều 1. Mở đầu\n1. {boilerplate}\n2. {boilerplate}",
        f"Điều 2. Phối hợp\n1. {boilerplate}",
        f"Điều 3. Bảo hành\n1. {boilerplate}",
        "Điều 4. Thanh lý\n1. Hai bên đối chiếu công nợ trước khi ký biên bản thanh lý hợp đồng.",
    ])
    new_rep = "\n".join([
        f"Điều 1. Mở đầu\n1. {boilerplate}",
        f"Điều 2. Phối hợp\n1. {boilerplate}",
        f"Điều 3. Bảo hành\n1. {boilerplate}",
        f"Điều 4. Thanh lý\n1. Hai bên đối chiếu công nợ trước khi ký biên bản thanh lý hợp đồng. {boilerplate}",
    ])
    res_rep = compare_structured_texts(old_rep, new_rep)
    StructuredComparisonResponse.model_validate(res_rep)
    assert all(not r.get("moved_text") for r in res_rep["alignments"])
    assert "TEXT_MOVED_ELSEWHERE" not in res_rep["warnings"]

    # (b) Repeated template boilerplate across 20 articles where zone 04 is deleted and zone 25 is added
    def zone_clause(z: int) -> str:
        return (
            f"Nhà thầu thực hiện kiểm tra định kỳ hằng tháng đối với hệ thống kỹ thuật phân khu {z:02d} "
            "theo đúng quy trình bảo trì tiêu chuẩn đã được phê duyệt."
        )

    old_tmpl = "\n".join(
        f"Điều {k}. Phân khu {k:02d}\n1. {zone_clause(k)}"
        for k in range(1, 21)
    )
    new_tmpl = "\n".join(
        [f"Điều {k}. Phân khu {k:02d}\n1. {zone_clause(k)}" for k in range(1, 21) if k != 4]
        + [f"Điều 25. Phân khu 25\n1. {zone_clause(25)}"]
    )
    res_tmpl = compare_structured_texts(old_tmpl, new_tmpl)
    StructuredComparisonResponse.model_validate(res_tmpl)
    assert all(not r.get("moved_text") for r in res_tmpl["alignments"])
    assert "TEXT_MOVED_ELSEWHERE" not in res_tmpl["warnings"]

    # (c) Shared legal framing with distinct substantive cores
    old_frame = (
        "Điều 1. Nghĩa vụ chung\n"
        "1. Hai bên tuân thủ pháp luật hiện hành.\n"
        "2. Các bên cam kết thực hiện đầy đủ nghĩa vụ bảo mật hồ sơ thiết kế kỹ thuật theo quy định của pháp luật hiện hành.\n"
        "Điều 2. Thuế và phí\n"
        "1. Mỗi bên tự kê khai nghĩa vụ tài chính phát sinh."
    )
    new_frame = (
        "Điều 1. Nghĩa vụ chung\n"
        "1. Hai bên tuân thủ pháp luật hiện hành.\n"
        "Điều 2. Thuế và phí\n"
        "1. Mỗi bên tự kê khai nghĩa vụ tài chính phát sinh. "
        "Các bên cam kết thực hiện đầy đủ nghĩa vụ khấu trừ thuế nhà thầu nước ngoài theo quy định của pháp luật hiện hành."
    )
    res_frame = compare_structured_texts(old_frame, new_frame)
    StructuredComparisonResponse.model_validate(res_frame)
    assert all(not r.get("moved_text") for r in res_frame["alignments"])
    assert "TEXT_MOVED_ELSEWHERE" not in res_frame["warnings"]


def test_moved_text_determinism_across_pythonhashseed():
    """Subprocess test across PYTHONHASHSEED=1,2,3 produces byte-identical JSON."""
    base = _make_ten_chapter_probe_doc()
    lines = base.splitlines()
    idx = [i for i, l in enumerate(lines) if re.match(r"\d+\.\d+\.", l)]
    mod = list(lines)
    moved_a = mod.pop(idx[5])
    mod.insert(idx[12], moved_a)
    new_doc = "\n".join(mod)

    script = (
        "from app.core.jobs import compare_structured_texts\n"
        "from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response\n"
        f"old_doc = {base!r}\n"
        f"new_doc = {new_doc!r}\n"
        "res = compare_structured_texts(old_doc, new_doc)\n"
        "print(serialize_structured_response(StructuredComparisonResponse.model_validate(res)).decode('utf-8'))\n"
    )
    outputs = []
    for seed in ("1", "2", "3"):
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONHASHSEED": seed, "PYTHONUTF8": "1"}
        proc = subprocess.run([sys.executable, "-c", script], cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
        outputs.append(proc.stdout)
    assert outputs[0] == outputs[1] == outputs[2]


def test_moved_text_performance_on_5000_clauses_stays_bounded(monkeypatch):
    """5,000-clause synthetic document (250 articles x 20 clauses) with moved clauses, deleted/added noise,
    and boilerplate stays fast and bounded."""
    from app.engines import clause_aligner
    from app.engines.text_diff import detect_moved_text

    monkeypatch.setattr(config, "MAX_STRUCTURE_NODES", 12_000)
    monkeypatch.setattr(clause_aligner, "MAX_STRUCTURE_NODES", 12_000)

    old_lines: list[str] = []
    new_lines: list[str] = []
    # 5,000 clauses across 250 articles (20 clauses/article):
    # move clause 500 into clause 3500, move clause 1500 (slightly edited) into clause 4200,
    # plus 20 unrelated deleted clauses and 20 unrelated added clauses.
    moved_500 = "Nhà thầu cung cấp chứng thư bảo lãnh thực hiện hợp đồng vô điều kiện do ngân hàng phát hành."
    moved_1500_old = "Đơn vị giám sát nghiệm thu chất lượng mối hàn siêu âm đường ống chính trong thời hạn 10 ngày."
    moved_1500_new = "Đơn vị giám sát nghiệm thu chất lượng mối hàn siêu âm đường ống chính trong thời hạn 15 ngày."

    for art in range(1, 251):
        old_lines.append(f"Điều {art}. Quy định chuyên ngành phân hệ số {art:03d}")
        new_lines.append(f"Điều {art}. Quy định chuyên ngành phân hệ số {art:03d}")
        for c in range(1, 21):
            i = (art - 1) * 20 + c
            if i == 500:
                old_lines.append(f"{c}. {moved_500}")
                continue
            if i == 1500:
                old_lines.append(f"{c}. {moved_1500_old}")
                continue
            if 2000 <= i < 2020:
                old_lines.append(f"{c}. Hạng mục tháo dỡ tạm thời công trình phụ trợ phân đoạn riêng mã {i * 13}.")
                continue
            base_clause = f"{c}. Quy định vận hành độc lập cho phân hệ kỹ thuật trạm số {i:04d} tại dự án."
            old_lines.append(base_clause)
            if i == 3500:
                new_lines.append(f"{c}. Quy định vận hành độc lập cho phân hệ kỹ thuật trạm số {i:04d} tại dự án. {moved_500}")
            elif i == 4200:
                new_lines.append(f"{c}. Quy định vận hành độc lập cho phân hệ kỹ thuật trạm số {i:04d} tại dự án. {moved_1500_new}")
            else:
                new_lines.append(base_clause)
        if art == 250:
            for k in range(21, 41):
                new_lines.append(f"{k}. Bổ sung yêu cầu chiếu sáng cảnh quan khu vực cổng phụ mã {k * 17}.")

    ot = parse_contract_pages([{"page_number": 1, "text": "\n".join(old_lines)}], "PLAIN_TEXT")
    nt = parse_contract_pages([{"page_number": 1, "text": "\n".join(new_lines)}], "PLAIN_TEXT")
    big_budget = AlignmentBudget(
        max_pairs=5_000_000,
        max_index_postings=20_000_000,
        max_score_work=50_000_000,
        max_lis=10_000_000,
        max_diff_total=50_000_000,
        max_recovery_work=5_000_000,
        max_b3_entities=50_000,
        max_b3_pair_candidates_total=1_000_000,
        max_b3_token_ops=2_000_000,
    )
    t0 = time.perf_counter()
    res = build_result(ot, nt, budget=big_budget)
    elapsed = time.perf_counter() - t0
    assert elapsed < 10.0, f"5000-clause build_result took too long: {elapsed:.2f}s"

    # Also measure standalone detect_moved_text post-pass on the 5,000+ records
    old_map = {n["node_id"]: n for n in res["old_document"]["nodes"]}
    new_map = {n["node_id"]: n for n in res["new_document"]["nodes"]}
    recs_copy = [{**r, "moved_text": []} for r in res["alignments"]]
    t_post = time.perf_counter()
    detect_moved_text(recs_copy, old_map, new_map)
    post_elapsed = time.perf_counter() - t_post
    assert post_elapsed < 0.5, f"detect_moved_text post-pass took too long on 5000 clauses: {post_elapsed:.3f}s"

    StructuredComparisonResponse.model_validate(res)
    linked_rows = [r for r in res["alignments"] if r.get("moved_text")]
    assert len(linked_rows) == 4  # 2 source DELETED rows + 2 target MODIFIED rows
