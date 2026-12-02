"""Independent 13-category evaluation corpus & Option A (H3a6) vs Option B+C (H3a7) comparison."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import unicodedata

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from app.core.jobs import compare_structured_texts

TEMPLATE = "Điều 1: Thực hiện hợp đồng\n1. Các bên thỏa thuận {} theo quy định."
NUMBER = "UNEXPLAINED_NUMBER_CHANGE"
NEGATION = "UNEXPLAINED_NEGATION_CHANGE"

# Independent 13-category corpus (every entry has explicit business ground truth under DEC-SAFE-20261201).
# expected_review=True: business contract requires needs_review=True (miss = FN).
# expected_review=False: pure benign wording/formatting edit (flag = FP).
# For "real_nominal_compounds", under DEC-SAFE-20261201, editing "không" inside a compound is an
# explicitly accepted conservative review signal (tracked separately as conservative_compound_flags!).
CORPUS = [
    # 1. Real negations (phủ định thực sự)
    ("real_negations", "bên mua không chịu chi phí phát sinh", "bên mua chịu chi phí phát sinh", True),
    ("real_negations", "hợp đồng chưa có hiệu lực pháp lý", "hợp đồng có hiệu lực pháp lý", True),
    ("real_negations", "bên bán cấm chuyển giao quyền sở hữu", "bên bán chuyển giao quyền sở hữu", True),
    ("real_negations", "bên thuê miễn trách nhiệm bồi thường", "bên thuê trách nhiệm bồi thường", True),
    ("real_negations", "đối tác chẳng đồng ý gia hạn", "đối tác đồng ý gia hạn", True),

    # 2. Real nominal compounds edited directly (tracked separately under DEC-SAFE-20261201)
    ("real_nominal_compounds_edited", "vận chuyển bằng đường hàng không", "vận chuyển bằng đường biển", True),
    ("real_nominal_compounds_edited", "gửi bằng hãng hàng không quốc gia", "gửi bằng tàu biển quốc gia", True),
    ("real_nominal_compounds_edited", "bàn giao không gian làm việc", "bàn giao mặt bằng làm việc", True),
    ("real_nominal_compounds_edited", "bảo trì hệ thống điều hòa không khí", "bảo trì hệ thống làm mát văn phòng", True),
    ("real_nominal_compounds_edited", "đóng gói chân không lô hàng", "đóng gói tiêu chuẩn lô hàng", True),

    # 2b. Real nominal compounds UNEDITED (must stay quiet!)
    ("real_nominal_compounds_unedited", "vận chuyển bằng đường hàng không tại kho", "vận chuyển bằng đường hàng không tại cảng", False),
    ("real_nominal_compounds_unedited", "bàn giao không gian làm việc tầng trệt", "bàn giao không gian làm việc tầng lửng", False),
    ("real_nominal_compounds_unedited", "đóng gói chân không theo mẫu mới", "đóng gói chân không theo mẫu chuẩn", False),

    # 3. Ambiguous contexts (ngữ cảnh nhập nhằng — MUST flag under DEC-SAFE-20261201)
    ("ambiguous_contexts", "cước hàng không bao gồm phí bốc xếp", "cước hàng bao gồm phí bốc xếp", True),
    ("ambiguous_contexts", "khi về đến cảng hàng không hư hỏng", "khi về đến cảng hàng hư hỏng", True),
    ("ambiguous_contexts", "bảo đảm trên đường hàng không bị hư hỏng", "bảo đảm trên đường hàng bị hư hỏng", True),
    ("ambiguous_contexts", "ngành hàng không áp dụng chiết khấu", "ngành hàng áp dụng chiết khấu", True),
    ("ambiguous_contexts", "bên B không gian làm giả hồ sơ", "bên B gian làm giả hồ sơ", True),

    # 4. Negation adjacent to compounds (phủ định nằm gần từ ghép)
    ("negation_near_compounds", "khách hàng không được hủy đơn", "khách hàng không phải hủy đơn", True),
    ("negation_near_compounds", "ngân hàng không bảo lãnh khoản vay", "ngân hàng bảo lãnh khoản vay", True),
    ("negation_near_compounds", "bên mua nhận hàng không đúng quy cách", "bên mua nhận hàng đúng quy cách", True),
    ("negation_near_compounds", "bên B không gian lận khi giao nhận", "bên B gian lận khi giao nhận", True),
    ("negation_near_compounds", "nhân viên rửa chân không sạch", "nhân viên rửa chân sạch", True),

    # 5. Modal verbs & scope modifiers
    ("modal_verbs_and_scope", "bên A không được phép bán", "bên A không cần phải bán", True),
    ("modal_verbs_and_scope", "bên A không có quyền chấm dứt", "bên A không có nghĩa vụ chấm dứt", True),
    ("modal_verbs_and_scope", "không bán cổ phần", "không chỉ chuyển nhượng cổ phần", True),
    ("modal_verbs_and_scope", "không được bán cổ phần", "chỉ không được bán cổ phần", True),
    ("modal_verbs_and_scope", "không có quyền chấm dứt hợp đồng", "không có quyền đơn phương chấm dứt hợp đồng", True),
    ("modal_verbs_and_scope", "bên A không được bán tại kho", "bên A không được thuê tại kho", False),
    ("modal_verbs_and_scope", "bên A không tiết lộ hồ sơ", "bên A không chia sẻ hồ sơ", False),

    # 6. Numeric compounds (non-numeric uses must stay quiet)
    ("numeric_compounds", "kế hoạch đầu tư phần mềm", "kế hoạch phát triển phần mềm", False),
    ("numeric_compounds", "cung cấp vật tư văn phòng", "cung cấp thiết bị văn phòng", False),
    ("numeric_compounds", "nguồn vốn tư bản trong nước", "nguồn vốn đầu tư trong nước", False),
    ("numeric_compounds", "doanh thu bán lẻ khu vực", "doanh thu bán buôn khu vực", False),
    ("numeric_compounds", "có một tỷ lệ nhỏ", "có tỷ lệ nhỏ", False),
    ("numeric_compounds", "triệu tập cuộc họp bất thường", "tổ chức cuộc họp bất thường", False),

    # 7. Numbers preceding triệu tập / tỷ lệ / tư bản (MUST flag!)
    ("numbers_before_compounds", "giao hai triệu tập tài liệu", "giao hai tập tài liệu", True),
    ("numbers_before_compounds", "nộp hai tỷ lệ phí", "nộp hai lệ phí", True),
    ("numbers_before_compounds", "giao 5 triệu tập tài liệu", "giao 5 tập tài liệu", True),
    ("numbers_before_compounds", "nộp 5 tỷ lệ phí", "nộp 5 lệ phí", True),
    ("numbers_before_compounds", "nộp thứ tư bản gốc", "nộp thứ năm bản gốc", True),

    # 8. Spelled-out numbers & contrasting ambiguous number words
    ("spelled_numbers", "thanh toán một trăm triệu đồng", "thanh toán hai trăm triệu đồng", True),
    ("spelled_numbers", "giao năm hồ sơ gốc", "giao một hồ sơ gốc", True),
    ("spelled_numbers", "lập thành hai bản chính", "lập thành bốn bản chính", True),
    ("spelled_numbers", "một bên có thể thông báo", "mỗi bên có thể thông báo", False),
    ("spelled_numbers", "gửi một thông báo bằng văn bản", "gửi thông báo bằng văn bản", False),

    # 9. Reordered tokens / swapped clauses (symmetric check!)
    ("reordered_tokens", "bên mua trả phí 5 lần", "bên mua trả 5 phí lần", True),
    ("reordered_tokens", "bên mua trả 5 phí lần", "bên mua trả phí 5 lần", True),
    ("reordered_tokens", "Đợt 1 không thanh toán, Đợt 2 thanh toán", "Đợt 1 thanh toán, Đợt 2 không thanh toán", True),
    ("reordered_tokens", "mã lô 17 và mã kiện 29", "mã lô 29 và mã kiện 17", True),

    # 10. Unicode, signs & accounting negatives
    ("unicode_and_signs", unicodedata.normalize("NFD", "ngành hàng không áp dụng chiết khấu"), "ngành hàng áp dụng chiết khấu", True),
    ("unicode_and_signs", "hệ số -\u00a05 điểm", "hệ số +\u00a05 điểm", True),
    ("unicode_and_signs", "hệ số -½ đơn vị", "hệ số +½ đơn vị", True),
    ("unicode_and_signs", "mức ~-5 điểm", "mức ~+5 điểm", True),
    ("unicode_and_signs", "chênh lệch ( 5.000 ) điểm", "chênh lệch 5.000 điểm", True),
    ("unicode_and_signs", "biên độ (5%) giá trị", "biên độ 5% giá trị", True),
    ("unicode_and_signs", "từ 5 - 10 bộ hồ sơ", "từ 5 – 10 bộ hồ sơ", False),
    ("unicode_and_signs", "hạng mục - 5 bộ hồ sơ", "hạng mục: 5 bộ hồ sơ", False),

    # 11. Entity overlap & formatting boundaries
    ("entity_overlap", "Hiệu lực ngày 05/03/2026.5 tại kho", "Hiệu lực ngày 5/3/2026.9 tại kho", True),
    ("entity_overlap", "Mức +05/03/2026 tại kho", "Mức -5/3/2026 tại kho", True),
    ("entity_overlap", "Số dư (5 triệu đồng)", "Số dư 5 triệu VND", True),
    ("entity_overlap", "thanh toán 100.000.000 đồng", "thanh toán 100.000.000 VND", False),
    ("entity_overlap", "giao hàng trong 05 ngày", "giao hàng trong 5 ngày", False),

    # 12. Multiple simultaneous changes
    ("multiple_simultaneous", "thanh toán 100 USD và không giao mã 17", "thanh toán 200 USD và giao mã 29", True),
    ("multiple_simultaneous", "giao 30 ngày không phạt (5.000)", "giao 90 ngày phạt 5.000", True),

    # 13. Long repeated content with single buried polarity/number change
    ("long_repeated_content",
     " ".join(["Bên A bảo quản lô hàng tại kho chính."] * 40 + ["Bên A không chịu phí lưu kho."]),
     " ".join(["Bên A bảo quản lô hàng tại kho chính."] * 40 + ["Bên A chịu phí lưu kho."]),
     True),
    ("long_repeated_content",
     " ".join(["Bên A bảo quản lô hàng tại kho chính."] * 40 + ["Mã lô 17 tại kho."]),
     " ".join(["Bên A bảo quản lô hàng tại kho chính."] * 40 + ["Mã lô 29 tại kho."]),
     True),
    ("long_repeated_content",
     " ".join(["Bên A bảo quản lô hàng tại kho chính."] * 40 + ["Giao hàng tại kho Bắc."]),
     " ".join(["Bên A bảo quản lô hàng tại kho chính."] * 40 + ["Giao hàng tại kho Nam."]),
     False),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=pathlib.Path, required=True)
    args = parser.parse_args()

    by_category = {}
    fn_cases = []
    fp_cases = []
    for cat, old_s, new_s, expected_review in CORPUS:
        res = compare_structured_texts(TEMPLATE.format(old_s), TEMPLATE.format(new_s))
        row = next(r for r in res["alignments"] if r["node_type"] == "CLAUSE")
        actual_review = row["needs_review"]
        slot = by_category.setdefault(cat, {
            "total": 0, "expected_flag": 0, "expected_quiet": 0,
            "tp": 0, "tn": 0, "fp": 0, "fn": 0,
        })
        slot["total"] += 1
        if expected_review:
            slot["expected_flag"] += 1
            if actual_review:
                slot["tp"] += 1
            else:
                slot["fn"] += 1
                fn_cases.append({"category": cat, "old": old_s, "new": new_s, "warnings": row["warnings"]})
        else:
            slot["expected_quiet"] += 1
            if actual_review:
                slot["fp"] += 1
                fp_cases.append({"category": cat, "old": old_s, "new": new_s, "warnings": row["warnings"]})
            else:
                slot["tn"] += 1

    report = {
        "schema": "aedd-h3a7-corpus-eval-v1",
        "policy": "DEC-SAFE-20261201 (Conservative Safety Net; synthetic 13-category corpus — no misleading aggregate accuracy headline)",
        "total_cases": len(CORPUS),
        "categories_count": len(by_category),
        "total_fn": len(fn_cases),
        "total_fp": len(fp_cases),
        "by_category": by_category,
        "false_negatives": fn_cases,
        "false_positives": fp_cases,
        "exit_code": 0 if (not fn_cases and not fp_cases) else 1,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "total_cases": report["total_cases"],
        "categories": report["categories_count"],
        "total_fn": report["total_fn"],
        "total_fp": report["total_fp"],
        "exit_code": report["exit_code"],
    }, indent=2))
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
