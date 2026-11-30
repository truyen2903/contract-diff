"""Curated annotations for two frozen N02 regions; never part of ContractDiff."""
from copy import deepcopy
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re

REVISION = "n02-clauses-v1"
TARGETS = ("N02-C014", "N02-C018")


def decompose(dataset):
    pair = next(p for p in dataset["pairs"] if p["pair_id"] == "N02")
    evidence = json.loads((Path(__file__).resolve().parents[1] / pair["evidence_file"]).read_text(encoding="utf-8"))
    lines = {s: pair[s + "_text"].splitlines() for s in ("old", "new")}
    offsets = {s: [0] for s in lines}
    for side in lines:
        for line in lines[side]:
            offsets[side].append(offsets[side][-1] + len(line) + 1)
    changes = {c["change_id"]: c for c in pair["changes"]}

    def block(side, first, end=None):
        end = first + 1 if end is None else end
        return (offsets[side][first], offsets[side][end] - 1)

    def part(side, line, start="", end=""):
        text = lines[side][line]
        a = text.index(start) if start else 0
        b = text.index(end, a + len(start)) if end else len(text)
        return (offsets[side][line] + a, offsets[side][line] + b)

    def quote(side, span):
        return pair[side + "_text"][span[0]:span[1]] if span else ""

    def location(side, span):
        if span is None:
            return None
        unit_ids = [i for i in range(len(lines[side]))
                    if offsets[side][i] < span[1] and offsets[side][i + 1] - 1 > span[0]]
        return {"start": span[0], "end": span[1], "unit_range": [min(unit_ids), max(unit_ids) + 1],
                "source_id": pair[side + "_source"],
                "pages": sorted({p for i in unit_ids for p in evidence[side]["canonical_units"][i]["pages"]})}

    def covered(side, span):
        result = []
        if span:
            for cid in TARGETS:
                a, b = changes[cid][side + "_range"]
                left, right = max(span[0], offsets[side][a]), min(span[1], offsets[side][b] - 1)
                if left < right:
                    result.append({"change_id": cid, "start": left, "end": right})
        return result

    events = {cid: [] for cid in TARGETS}
    unchanged = []

    def add(old, new, description, labels=None):
        old_text, new_text = quote("old", old), quote("new", new)
        coverage = {s: covered(s, span) for s, span in (("old", old), ("new", new))}
        assert coverage["old"] or coverage["new"], description
        if old_text == new_text and not labels:
            unchanged.append({"description": description, "old_location": location("old", old),
                              "new_location": location("new", new), "coverage": coverage})
            return
        if labels is None:
            # Only punctuation/case/spacing differences receive FORMAT_ONLY.
            norm = lambda text: re.sub(r"[\W_]+", "", text, flags=re.UNICODE).casefold()
            labels = ["FORMAT_ONLY"] if norm(old_text) == norm(new_text) else ["MODIFIED"]
        owner = (coverage["old"] or coverage["new"])[0]["change_id"]
        event = {"event_id": f"{owner}-E{len(events[owner]) + 1:03d}", "labels": labels,
                 "text_changed": True, "text_changed_origin": "ai_review_of_exact_source_spans",
                 "description": description, "old_quote": old_text, "new_quote": new_text,
                 "old_location": location("old", old), "new_location": location("new", new),
                 "coverage": coverage, "granularity": "heading_or_clause_or_item_relation",
                 "semantic_review": {"meaning_changed": None, "description": "Chưa đánh giá riêng về ngữ nghĩa.",
                                     "origin": "ai", "scored": False}}
        event["context_only_sides"] = [s for s, span in (("old", old), ("new", new)) if span and not coverage[s]]
        events[owner].append(event)

    O = lambda first, end=None: block("old", first, end)
    N = lambda first, end=None: block("new", first, end)
    op = lambda line, start="", end="": part("old", line, start, end)

    # Price/advance/payment: do not mistake the long intervening block for an insertion.
    add(O(117), N(120), "Sửa mục chi phí chưa tính trong giá hợp đồng; thêm yêu cầu phù hợp quy định quản lý chi phí.")
    add(O(101), N(272), "Tách phần tạm ứng/thanh toán từ Điều 12 cũ thành tiêu đề Điều 28; Điều 13 mới giữ phần giá hợp đồng.", ["SPLIT", "RENUMBERED", "MOVED"])
    add(O(118), N(273, 275), "Khoản tạm ứng 3 → 1 tại Điều 28; các ô ngày, tỷ lệ và số tiền chuyển thành dẫn ĐKCT.", ["MODIFIED", "MOVED", "RENUMBERED"])
    add(op(119, end=" Số lần thanh toán"), N(275), "Tiêu đề tiến độ thanh toán 4 → 2 tại Điều 28.", ["MOVED", "RENUMBERED"])
    add(op(119, "Số lần thanh toán", " Lần 1"), N(276), "Thay ô số lần thanh toán và phần giải thích thỏa thuận bằng dẫn ĐKCT.")
    add(op(119, "Lần 1", " Lần cuối cùng"), N(277), "Gộp hai mẫu Lần 1/Lần 2 theo hạng mục và tỷ lệ thành một dòng giá trị thanh toán theo các lần tại ĐKCT.", ["MODIFIED", "MERGED"])
    add(op(119, "Lần cuối cùng", " Trong vòng"), N(278), "Sửa cách gọi nhà thầu trong câu về lần thanh toán cuối.")
    add(op(119, "Trong vòng"), N(279), "Thay ô số ngày thanh toán bằng ĐKCT và đổi cách gọi Nhà thầu tư vấn.")
    add(O(120), N(280), "Tiêu đề hồ sơ thanh toán 5 → 3 tại Điều 28.", ["MOVED", "RENUMBERED"])
    add(O(134), N(294), "Đổi Nhà thầu thành Nhà thầu tư vấn trong đề nghị thanh toán của hợp đồng đơn giá điều chỉnh.")
    add(op(135, end=" (Trường hợp"), N(296), "Khoản đồng tiền thanh toán 6 → 5; giữ đồng tiền Việt Nam.", ["RENUMBERED"])
    add(op(135, "(Trường hợp"), N(297), "Viết tắt hồ sơ mời thầu/yêu cầu thành HSMT/HSYC trong trường hợp thanh toán có yếu tố nước ngoài.")
    add(None, N(295), "Thêm khoản 4: hợp đồng đơn giản, quy mô nhỏ có thể thỏa thuận tạm ứng hoặc không tạm ứng.", ["ADDED"])

    # Contract adjustment: preserve the actual many-to-one rewritten clause as one relation.
    add(O(136), N(121), "Điều chỉnh hợp đồng 13 → 14, thêm cụm tư vấn xây dựng và đặt trước phần tạm ứng/thanh toán.", ["MOVED", "RENUMBERED", "MODIFIED"])
    add(op(144, end=" Thực hiện"), N(122), "Đưa tiêu đề điều chỉnh giá từ khoản 3 lên khoản 1 và thêm Phương pháp.", ["MOVED", "RENUMBERED", "MODIFIED"])
    add(op(144, "Thực hiện"), N(123), "Thay câu dẫn Thông tư chung bằng phương pháp tại Phụ lục I và các yêu cầu lựa chọn phương pháp.", ["MODIFIED", "CROSS_REF_CHANGE"])
    add(None, N(124), "Thêm phương pháp điều chỉnh tiền lương chuyên gia cho hợp đồng thanh toán theo thời gian.", ["ADDED"])
    add(O(137), N(125), "Tiêu đề điều chỉnh khối lượng 1 → 2 và thêm cụm của hợp đồng tư vấn.", ["RENUMBERED", "MODIFIED"])
    add(O(138, 141), N(126, 129), "Thay ba điểm về khối lượng trọn gói/đơn giá/phát sinh bằng dẫn Điều 37, khoản 13 Điều 1 NĐ50/2021, Điều 4 Thông tư và các trường hợp tại ĐKCT.", ["MODIFIED", "MERGED", "CROSS_REF_CHANGE"])
    add(O(141), N(129), "Tiêu đề điều chỉnh tiến độ 2 → 3, sửa tên hợp đồng tư vấn.", ["RENUMBERED", "MODIFIED"])
    add(O(142, 144), N(130), "Thay hai điểm xử lý chậm tiến độ do lỗi nhà thầu/chủ đầu tư bằng dẫn Điều 39 NĐ37/2015; các trường hợp cụ thể có dòng ĐKCT riêng.", ["MODIFIED", "MERGED", "CROSS_REF_CHANGE"])
    add(None, N(131), "Thêm yêu cầu đánh giá tác động bất khả kháng khi điều chỉnh tiến độ, dẫn điểm a khoản 2 Điều 39.", ["ADDED", "CROSS_REF_CHANGE"])
    add(None, N(132), "Thêm trường hợp tạm dừng theo yêu cầu cơ quan nhà nước, dẫn điểm d khoản 2 Điều 39.", ["ADDED", "CROSS_REF_CHANGE"])
    add(None, N(133), "Thêm việc hai bên đánh giá tác động yêu cầu tạm dừng để thỏa thuận tiến độ.", ["ADDED"])
    add(None, N(134), "Thêm việc thỏa thuận các khoản chi phí hợp lý phát sinh do kéo dài thời gian.", ["ADDED"])
    add(None, N(135), "Thêm dòng dẫn các trường hợp điều chỉnh tiến độ sang ĐKCT.", ["ADDED"])
    add(O(145), None, "Không còn khoản riêng Điều 13.4 về điều chỉnh các nội dung khác trong phần thân hợp đồng mới được chọn.", ["DELETED"])

    # Guarantee text now occurs in C007; its destination is context, never counted again here.
    add(O(146), N(39), "Chuyển tiêu đề bảo đảm/bảo lãnh từ Điều 14 lên Điều 6; đoạn đích thuộc C007.", ["MOVED", "RENUMBERED"])
    add(O(147), N(41), "Khoản bảo đảm 1 → 2: tỷ lệ % giá hợp đồng thành giá trị tại ĐKCT; bản mới có từ lặp bảo bảo.", ["MODIFIED", "RENUMBERED"])
    add(O(148), N(42), "Khoản 2 → 3: sửa từ chối hợp đồng đã ký thành sau khi có hiệu lực, thêm các trường hợp vi phạm khác.", ["MODIFIED", "RENUMBERED"])
    add(O(149), N(43), "Khoản hoàn trả bảo đảm 3 → 4; đổi viết hoa Nhà thầu tư vấn.", ["RENUMBERED", "FORMAT_ONLY"])
    add(op(150, end=" Giá trị của bảo lãnh"), N(44), "Khoản nộp bảo lãnh 4 → 5; đổi cách gọi các bên và cách trình bày liên danh.", ["MODIFIED", "RENUMBERED"])
    add(op(150, "Giá trị của bảo lãnh"), N(45), "Tách câu khấu trừ bảo lãnh thành khoản 6; câu chữ giữ nguyên.", ["SPLIT", "RENUMBERED"])

    # One event per title, clause or lettered item; exact unchanged passages are audited separately.
    for old, new, description in [
        (151,136,"Tiêu đề Điều 15: đổi hoa/thường Nhà thầu tư vấn."),
        (152,137,"Tiêu đề quyền nhà thầu: đổi hoa/thường."),
        (153,138,"Điểm quyền a: đổi hoa/thường Chủ đầu tư và dấu kết câu."),
        (154,139,"Điểm quyền b: đổi hoa/thường Chủ đầu tư và dấu kết câu."),
        (155,140,"Điểm quyền c: đổi hoa/thường Chủ đầu tư và dấu kết câu."),
        (156,141,"Điểm quyền d: đổi dấu kết câu."),
        (157,142,"Điểm quyền đ: Bên giao thầu → Chủ đầu tư, đổi dấu kết câu."),
        (158,(143,145),"Điểm quyền e: đổi hoa/thường và ngắt đoạn chữ thi công; không thêm yêu cầu mới."),
        (159,145,"Tiêu đề nghĩa vụ nhà thầu: đổi hoa/thường."),
        (160,146,"Điểm nghĩa vụ a: đổi dấu kết câu."),
        (161,147,"Điểm nghĩa vụ b: sửa lien quan → liên quan, đổi hoa/thường và dấu kết câu."),
        (162,148,"Điểm nghĩa vụ c: đổi hoa/thường và dấu kết câu."),
        (163,149,"Điểm nghĩa vụ d: đổi hoa/thường và dấu kết câu."),
        (164,150,"Điểm nghĩa vụ đ: đổi dấu kết câu."),
        (165,(151,154),"Điểm nghĩa vụ e: Bên nhận thầu → Nhà thầu tư vấn, đổi cách ngắt đoạn và hoa/thường."),
        (166,154,"Điểm nghĩa vụ g: đổi dấu kết câu."),
        (167,155,"Điểm nghĩa vụ h: đổi hoa/thường Chủ đầu tư, Hợp đồng."),
        (168,156,"Điểm nghĩa vụ i: đổi hoa/thường Chủ đầu tư."),
        (169,157,"Điểm nghĩa vụ k: đổi hoa/thường Chủ đầu tư."),
        (170,158,"Điểm nghĩa vụ l: đổi hoa/thường Chủ đầu tư."),
        (171,159,"Điểm nghĩa vụ m: thêm số lượng và thời gian theo đúng tiến độ được thỏa thuận."),
        (172,160,"Điểm nghĩa vụ n: đổi hoa/thường và dấu kết câu."),
        (173,161,"Điểm nghĩa vụ q: thêm phần mở đầu Đối với tư vấn giám sát thi công xây dựng công trình."),
        (174,162,"Điểm nghĩa vụ s giữ nguyên."),
        (175,163,"Tiêu đề Điều 16: đổi hoa/thường Chủ đầu tư."),
        (176,164,"Tiêu đề quyền chủ đầu tư: đổi hoa/thường."),
        (177,165,"Quyền chủ đầu tư a: sản phẩn → sản phẩm, bỏ xây dựng trong tên sản phẩm."),
        (178,166,"Quyền chủ đầu tư b: bỏ xây dựng trong tên sản phẩm và đổi dấu kết câu."),
        (179,167,"Quyền chủ đầu tư c: đổi hoa/thường Nhà thầu và xuất hiện từ tư vấn lặp."),
        (180,168,"Quyền chủ đầu tư d: đổi dấu kết câu."),
        (181,169,"Quyền chủ đầu tư đ: Bên nhận thầu → Nhà thầu tư vấn."),
        (182,170,"Tiêu đề nghĩa vụ chủ đầu tư: đổi hoa/thường."),
        (183,171,"Nghĩa vụ chủ đầu tư a: đổi hoa/thường Nhà thầu và dấu kết câu."),
        (184,172,"Nghĩa vụ chủ đầu tư b: đổi dấu kết câu."),
        (185,173,"Nghĩa vụ chủ đầu tư c: đổi hoa/thường Nhà thầu và dấu kết câu."),
        (186,174,"Nghĩa vụ chủ đầu tư d: đổi hoa/thường Nhà thầu và dấu kết câu."),
        (187,175,"Nghĩa vụ chủ đầu tư đ: HSMT/HSYC thay tên đầy đủ; Bên nhận thầu → Nhà thầu tư vấn."),
        (188,176,"Nghĩa vụ chủ đầu tư e: đổi hoa/thường và dấu kết câu."),
        (189,177,"Nghĩa vụ chủ đầu tư g: Bên nhận thầu → Nhà thầu tư vấn, đổi dấu kết câu."),
        (190,178,"Nghĩa vụ chủ đầu tư h: Bên giao thầu → Chủ đầu tư, đổi hoa/thường."),
        (191,179,"Tiêu đề Điều 17 giữ nguyên."),
        (192,180,"Nhà thầu phụ khoản 1: thêm yêu cầu chấp thuận bằng văn bản, đổi hoa/thường."),
        (193,181,"Nhà thầu phụ khoản 2: Nhà thầu → Nhà thầu tư vấn, đổi hoa/thường."),
        (194,182,"Nhà thầu phụ khoản 3: Nhà thầu → Nhà thầu tư vấn, đổi hoa/thường."),
        (195,183,"Tiêu đề Điều 18: Nhà thầu → Nhà thầu tư vấn."),
        (196,184,"Nhân lực khoản 1: Nhà thầu → Nhà thầu tư vấn, đổi hoa/thường."),
        (197,185,"Nhân lực khoản 2: Nhà thầu → Nhà thầu tư vấn, đổi hoa/thường."),
        (198,186,"Nhân lực khoản 3: ô thời hạn ngày → ĐKCT; Nhà thầu → Nhà thầu tư vấn."),
        (199,187,"Nhân lực khoản 4: Nhà thầu → Nhà thầu tư vấn, đổi hoa/thường."),
        (200,188,"Nhân lực khoản 5: Nhà thầu → Nhà thầu tư vấn, đổi hoa/thường."),
        (201,189,"Nhân lực khoản 6: Nhà thầu → Nhà thầu tư vấn, đổi dấu câu."),
    ]:
        add(O(old), N(*new) if isinstance(new, tuple) else N(new), description)

    add(op(202, end=" Nhà thầu sẽ"), N(190), "Tiêu đề Điều 19 giữ nguyên.")
    add(op(202, "Nhà thầu sẽ"), N(191), "Bản quyền: Nhà thầu → Nhà thầu tư vấn, đổi hoa/thường.")
    add(op(203, end=" Chủ đầu tư sẽ"), N(192), "Cam kết không vi phạm bản quyền: đổi cách gọi Nhà thầu tư vấn và hoa/thường.")
    add(op(203, "Chủ đầu tư sẽ"), N(193), "Câu trách nhiệm bản quyền: đổi cách gọi Nhà thầu tư vấn; bản mới có dấu phẩy sau không.")
    add(op(204, end=" Nhà thầu phải"), N(194), "Tiêu đề Điều 20 giữ nguyên.")
    add(op(204, "Nhà thầu phải"), N(195), "Bảo hiểm: bỏ từ phải trong Nhà thầu phải mua bảo hiểm.", ["MODIFIED", "MODALITY_SIGNAL_CHANGE"])
    add(O(205), N(196), "Tiêu đề Điều 21 giữ nguyên.")
    add(O(206), None, "Không còn khoản liệt kê hang caster, cổ vật, khảo cổ, túi bùn trong phần bất khả kháng của thân hợp đồng mới được chọn.", ["DELETED"])
    add(None, N(197), "Thêm khoản định nghĩa rủi ro và trách nhiệm quản lý, xử lý rủi ro.", ["ADDED"])
    add(None, N(198), "Thêm định nghĩa đầy đủ bất khả kháng và dẫn NĐ37/2015, Luật Dân sự tại Điều 21.2.", ["ADDED", "CROSS_REF_CHANGE"])
    for old, new, desc, labels in [
        (207,202,"Tiêu đề trách nhiệm rủi ro 2 → 4.",["RENUMBERED"]),
        (208,203,"Rủi ro điểm a: Bên nhận thầu → Nhà thầu tư vấn.",None),
        (209,204,"Rủi ro điểm b: đổi dấu kết câu.",None),
        (210,205,"Rủi ro điểm c: đổi cách gọi hai bên và dấu kết câu.",None),
        (211,206,"Rủi ro điểm d: đổi cách gọi hai bên.",None),
        (212,199,"Tiêu đề thông báo bất khả kháng giữ nguyên.",None),
        (213,200,"Thông báo bất khả kháng điểm a: đổi dấu kết câu.",None),
        (214,201,"Thông báo bất khả kháng điểm b giữ nguyên.",None),
        (215,207,"Tiêu đề trách nhiệm bất khả kháng 4 → 5, thêm dấu hai chấm.",["RENUMBERED"]),
        (216,208,"Bất khả kháng điểm a: Bên nhận thầu → Nhà thầu tư vấn.",None),
        (217,209,"Quyền gia hạn do bất khả kháng: đổi hoa/thường Hợp đồng.",None),
        (218,210,"Quyền thanh toán chi phí bất khả kháng giữ nguyên.",None),
        (219,211,"Xem xét đề nghị bất khả kháng: đổi cách gọi các bên và dấu kết câu.",None),
        (220,212,"Ngoại lệ nghĩa vụ thanh toán khi bất khả kháng giữ nguyên.",None),
        (221,213,"Tiêu đề chấm dứt do bất khả kháng 5 → 6 và viết lại tên khoản.",["MODIFIED","RENUMBERED"]),
        (222,214,"Điều kiện thông báo chấm dứt do bất khả kháng: đổi dấu kết câu.",None),
        (223,215,"Thanh toán khi chấm dứt do bất khả kháng: đổi cách gọi các bên.",None),
        (224,216,"Công việc đã được thực hiện mà giá đã nêu → đã được hoàn thành theo giá đã nêu.",None),
        (225,(217,219),"Chi phí vật tư/thiết bị: đổi tên gọi, sửa cuối câu sử. → sử dụng., đổi dấu câu/ngắt dòng.",None),
        (226,219,"Tiêu đề Điều 22 giữ nguyên.",None),
    ]:
        add(O(old), N(*new) if isinstance(new, tuple) else N(new), desc, labels)

    add(op(227, end=" Nếu nhà thầu"), N(220), "Tiêu đề tạm ngừng bởi chủ đầu tư: đổi hoa/thường.")
    add(op(227, "Nếu nhà thầu", " 2.Tạm ngừng"), N(221), "Viết lại yêu cầu thông báo bằng văn bản khi chủ đầu tư tạm ngừng công việc.")
    add(op(227, "2.Tạm ngừng"), N(222), "Tiêu đề tạm ngừng bởi nhà thầu: Nhà thầu → Nhà thầu tư vấn và sửa khoảng trắng.")
    for old, new, desc in [
        (228,223,"Tạm ngừng điểm a: đổi Nhà thầu tư vấn, hoa/thường và dấu kết câu; giữ mốc 28 ngày."),
        (229,224,"Tạm ngừng điểm b: đổi Nhà thầu tư vấn, hoa/thường và dấu kết câu."),
        (230,225,"Tạm ngừng điểm c: đổi Nhà thầu tư vấn và hoa/thường."),
        (231,226,"Thông báo trước tạm ngừng: đổi hoa/thường Hợp đồng."),
    ]:
        add(O(old), N(new), desc)

    add(O(232), N(227), "Tiêu đề Chấm dứt hợp đồng: Điều 23 → 24; giữ đúng số 24 in trong PDF mới.", ["RENUMBERED"])
    add(op(233, end=" Chủ đầu tư có thể"), N(228), "Tiêu đề chấm dứt bởi chủ đầu tư: đổi hoa/thường Hợp đồng.")
    add(op(233, "Chủ đầu tư có thể"), N(229), "Thông báo chấm dứt: ô số ngày → ĐKCT; Nhà thầu → Nhà thầu tư vấn.")
    for old, new, desc, labels in [
        (234,230,"Chấm dứt điểm a: dẫn Điều 14 → Điều... để trống, đổi cách gọi nhà thầu.",["MODIFIED","CROSS_REF_CHANGE"]),
        (235,231,"Chấm dứt điểm b: ô số ngày sửa sai sót → ĐKCT; đổi cách gọi nhà thầu.",None),
        (236,232,"Chấm dứt điểm c: dẫn Điều 11 → Điều...; 45 ngày liên tục → ĐKCT.",["MODIFIED","CROSS_REF_CHANGE","DATE_DURATION_CHANGE"]),
        (237,233,"Chấm dứt điểm d: đổi hoa/thường và dấu kết câu.",None),
        (238,234,"Chấm dứt điểm đ: Nhà thầu → Nhà thầu tư vấn; đổi dấu kết câu.",None),
        (239,235,"Chấm dứt điểm e: dẫn Điều 25 → Điều...; đổi cách gọi nhà thầu.",["MODIFIED","CROSS_REF_CHANGE"]),
        (240,236,"Chấm dứt điểm g: đổi cách gọi nhà thầu, hoa/thường và dấu kết câu.",None),
    ]:
        add(O(old), N(new), desc, labels)
    add(op(241, end=" Sau khi chấm dứt"), N(237), "Chấm dứt điểm h: dẫn Điều 21 → Điều... để trống.", ["MODIFIED","CROSS_REF_CHANGE"])
    add(op(241, "Sau khi chấm dứt"), N(238), "Đoạn thuê nhà thầu tiếp tục công việc: Nhà thầu → Nhà thầu tư vấn, đổi hoa/thường.")
    add(op(242, end=" Nhà thầu có thể"), N(239), "Tiêu đề chấm dứt bởi nhà thầu: thêm tư vấn và đổi hoa/thường.")
    add(op(242, "Nhà thầu có thể"), N(240), "Thời hạn báo trước chấm dứt của nhà thầu: ô số ngày → ĐKCT; thêm tư vấn.")
    for old, new, desc, labels in [
        (243,241,"Chấm dứt bởi nhà thầu điểm a: 45 ngày liên tục → khoảng thời gian tại ĐKCT.",["MODIFIED","DATE_DURATION_CHANGE"]),
        (244,(242,244),"Chấm dứt bởi nhà thầu điểm b: Điều 25 → Điều...; 45 ngày → ĐKCT; sửa tên phần tranh chấp.",["MODIFIED","CROSS_REF_CHANGE","DATE_DURATION_CHANGE"]),
        (245,244,"Chấm dứt bởi nhà thầu điểm c: Điều 25 → Điều...; đổi dấu kết câu.",["MODIFIED","CROSS_REF_CHANGE"]),
        (246,245,"Chấm dứt bởi nhà thầu điểm d: không dưới... ngày → thời gian tại ĐKCT; thêm tư vấn.",None),
        (247,246,"Chấm dứt bởi nhà thầu điểm đ: xẩy ra → xảy ra; đổi hoa/thường Chủ đầu tư.",None),
        (248,247,"Quyền/nghĩa vụ sau chấm dứt giữ nguyên.",None),
        (249,248,"Kết thúc công việc sau chấm dứt: thêm tư vấn và bỏ dấu phẩy sau hợp đồng.",None),
        (250,249,"Thanh toán khi chấm dứt: Điều 12 → hai dẫn Điều... về giá và tạm ứng/thanh toán.",["MODIFIED","CROSS_REF_CHANGE"]),
    ]:
        add(O(old), N(*new) if isinstance(new, tuple) else N(new), desc, labels)

    # Settlement moved before acceptance/time; complaint and reward swap their order.
    add(O(258), N(250), "Quyết toán/thanh lý: Điều 26 → 25, chuyển lên trước nghiệm thu và tiến độ.", ["MOVED","RENUMBERED","FORMAT_ONLY"])
    add(op(259, end=" Trong vòng"), N(251), "Tiêu đề Quyết toán hợp đồng: đổi hoa/thường.")
    add(None, N(252), "Thêm điểm a dẫn Điều 22 NĐ37/2015, khoản 7 Điều 1 NĐ50/2021 về quyết toán.", ["ADDED","CROSS_REF_CHANGE"])
    add(op(259, "Trong vòng"), N(253), "Đặt hồ sơ quyết toán vào điểm b, đổi Nhà thầu tư vấn, hoa/thường và dấu ô trống.", ["MODIFIED","RENUMBERED"])
    for old, new, desc in [(260,254,"Hồ sơ quyết toán: đổi ký hiệu a) thành gạch đầu dòng, đổi dấu kết câu."),
                          (261,255,"Hồ sơ quyết toán: đổi ký hiệu b) thành gạch đầu dòng, đổi dấu kết câu."),
                          (262,256,"Hồ sơ quyết toán: đổi ký hiệu c) thành gạch đầu dòng, đổi Nhà thầu tư vấn và hoa/thường.")]:
        add(O(old), N(new), desc, ["MODIFIED","RENUMBERED"])
    add(op(263, end=" Sau khi hai bên"), N(257), "Đặt việc bổ sung/thống nhất tài liệu quyết toán vào điểm c, đổi Nhà thầu tư vấn.", ["MODIFIED","RENUMBERED"])
    add(op(263, "Sau khi hai bên"), N(258), "Tách thành điểm d; sau khi hai bên thống nhất tài liệu → sau khi hợp đồng được quyết toán theo quy định.", ["MODIFIED","SPLIT"])
    add(O(264), N(259), "Thanh lý: Điều 23 → Điều... để trống, đổi hoa/thường hợp đồng.", ["MODIFIED","CROSS_REF_CHANGE"])

    # These old excerpts belong to C010; only the new-side ranges are owned/scored here.
    add(O(89), N(260), "Tách tiêu đề nghiệm thu cũ Điều 10 thành Điều 26; căn cứ nghiệm thu nằm ở Điều 12 mới.", ["SPLIT","RENUMBERED","MOVED"])
    for first, end, new_first, new_end, desc in [
        ("2. Nghiệm thu", " Lần 1:",261,262,"Nghiệm thu: ô số lần → ĐKCT, bỏ số khoản 2."),
        ("Lần 1:", " Lần 2:",262,263,"Nghiệm thu lần 1: ô công việc → ĐKCT; Nhà thầu → Nhà thầu tư vấn."),
        ("Lần 2:", " Lần cuối:",263,264,"Nghiệm thu lần 2: ô công việc → ĐKCT; Nhà thầu → Nhà thầu tư vấn."),
        ("Lần cuối:", " Biên bản nghiệm thu",264,265,"Nghiệm thu lần cuối: Nhà thầu → Nhà thầu tư vấn, đổi hoa/thường."),
        ("Biên bản nghiệm thu", "",265,266,"Câu biên bản nghiệm thu chất lượng có ghi khối lượng giữ nguyên."),
    ]:
        add(op(95, first, end), N(new_first,new_end), desc)
    add(O(96), N(266), "Thời gian/tiến độ: Điều 11 → 27, đổi hoa/thường tiêu đề và chuyển sau quyết toán/nghiệm thu.", ["MOVED","RENUMBERED","FORMAT_ONLY"])
    for old, new_first, new_end, desc in [
        (97,267,268,"Tổng thời gian thực hiện: ô ngày và phần giải thích tính thời gian → ĐKCT."),
        (98,268,270,"Tiến độ chi tiết: hai mẫu ngày hoàn thành từng phần → dòng thời gian/công việc tại ĐKCT."),
        (99,270,271,"Thông báo chậm tiến độ: Nhà thầu → Nhà thầu tư vấn, đổi hoa/thường."),
        (100,271,272,"Gia hạn do lỗi nhà thầu: Nhà thầu → Nhà thầu tư vấn, đổi hoa/thường."),
    ]:
        add(O(old), N(new_first,new_end), desc)

    add(O(254), N(298), "Khiếu nại/tranh chấp: Điều 25 → 29, thêm hòa giải và chuyển trước phần thưởng/phạt.", ["MOVED","RENUMBERED","MODIFIED"])
    add(op(255, end=" Trong vòng 30 ngày kể từ ngày phát hiện"), N(299), "Khiếu nại: ô thời hạn đưa căn cứ/dẫn chứng → ĐKCT; đổi hoa/thường hợp đồng.")
    add(op(255, "Trong vòng 30 ngày kể từ ngày phát hiện", " Trong vòng 30 ngày kể từ ngày nhận"), N(300), "Thời hạn thông báo khiếu nại 30 ngày giữ nguyên.")
    add(op(255, "Trong vòng 30 ngày kể từ ngày nhận"), N(301), "Thời hạn phản hồi khiếu nại 30 ngày giữ nguyên.")
    add(op(256, end=" Trường hợp thương lượng"), N(302), "Câu thương lượng/hòa giải: đổi hoa/thường hợp đồng.")
    add(None, N(303), "Thêm dòng thời gian tiến hành hòa giải tại ĐKCT.", ["ADDED"])
    add(op(256, "Trường hợp thương lượng"), N(304), "Thời gian gửi tranh chấp ra trọng tài/tòa án: ô số ngày → ĐKCT, viết lại cách diễn đạt.")
    add(None, N(305), "Thêm dòng Giải quyết tranh chấp dẫn ĐKCT.", ["ADDED"])
    add(O(257), N(306), "Sửa ảnh hướng → ảnh hưởng trong hiệu lực điều khoản tranh chấp.")
    add(O(251), N(307), "Thưởng/phạt: Điều 24 → 30, đổi trách nhiệm do vi phạm thành bồi thường thiệt hại, chuyển sau tranh chấp.", ["MOVED","RENUMBERED","MODIFIED"])
    add(O(252), N(308), "Thưởng: mẫu số tháng, tỷ lệ % giá hợp đồng và trần % phần làm lợi được viết lại thành khoảng thời gian và mức tối đa tại ĐKCT.")
    add(op(253, end=" Đối với nhà thầu:"), N(309), "Tiêu đề phạt vi phạm hợp đồng giữ nguyên.")
    add(op(253, "Đối với nhà thầu:", " Đối với chủ đầu tư:"), N(310), "Phạt chậm tiến độ: các ô ngày/tỷ lệ/trần phạt chuyển sang ĐKCT; bỏ mẫu phạt cho... ngày chậm.")
    add(op(253, "Đối với chủ đầu tư:"), N(311), "Bồi thường chậm thanh toán: Điều 12 → hai Điều... về giá và tạm ứng/thanh toán; đổi Nhà thầu tư vấn.", ["MODIFIED","CROSS_REF_CHANGE"])
    add(None, N(312,314), "Thêm khoản 3 Bồi thường thiệt hại và dòng dẫn ĐKCT.", ["ADDED"])

    add(op(265, end=" Các bên đồng ý"), N(314), "Điều khoản chung: Điều 27 → 31, giữ tên điều.", ["RENUMBERED"])
    add(op(265, "Các bên đồng ý", " Các bên cam kết"), N(315), "Điều khoản chung: trình bầy → trình bày, đổi hoa/thường hợp đồng.")
    add(op(265, "Các bên cam kết", " Hợp đồng này có hiệu lực"), N(316), "Cam kết thực hiện: đổi hoa/thường hợp đồng.")
    add(op(265, "Hợp đồng này có hiệu lực", " (trường hợp thời gian"), N(317), "Hiệu lực: mẫu ngày/tháng/năm → thời điểm tại ĐKCT.")
    add(op(265, "(trường hợp thời gian", " Hợp đồng này bao gồm"), N(318), "Ngoặc về thời gian hiệu lực khác: đổi viết hoa đầu câu.")
    add(op(265, "Hợp đồng này bao gồm"), N(319), "Số trang/phụ lục/bản, ngôn ngữ, giá trị pháp lý và số bản mỗi bên giữ được chuyển sang một dòng ĐKCT.")
    add(O(266), None, "Khối đại diện/ký tên cuối bản cũ không có trong phạm vi thân hợp đồng mới được chọn; không kết luận xóa khỏi toàn bộ mẫu/PDF.", ["DELETED"])

    return {"revision": REVISION, "pair_id": "N02", "events": events, "unchanged_segments": unchanged,
            "policy": "One heading, clause, lettered item or inseparable rewrite relation per event; not one character edit per event.",
            "coverage_policy": "Each non-whitespace character in the four target region sides is owned exactly once; excerpts outside them are context only.",
            "scope_note": "Text comparison is limited to the frozen selected main-body scope; no legal or whole-PDF deletion claims.",
            "structural_context": [
                {"type": "SPLIT", "old": "Điều 12", "new": ["Điều 13", "Điều 28"], "scored_separately": False},
                {"type": "SPLIT", "old": "Điều 10", "new": ["Điều 12", "Điều 26"], "scored_separately": False},
                {"type": "MOVED", "old": "Điều 14", "new": ["Điều 6"], "related_change_id": "N02-C007", "scored_separately": False},
            ]}


def apply_decomposition(review, dataset):
    result = deepcopy(review)
    annotation = decompose(dataset)
    timestamp = datetime.now(timezone.utc).isoformat()
    for cid in TARGETS:
        previous = result["decisions"][cid]
        if previous.get("annotation_revision") == REVISION:
            continue
        result["decisions"][cid] = {
            **previous, "events": annotation["events"][cid], "annotation_revision": REVISION,
            "annotation_history": {"previous_record": previous, "revision": REVISION, "updated_at": timestamp},
            "review_scope": "decomposed_textual_items", "needs_atomic_decomposition": False,
            "reviewed_at": timestamp, "review_origin": "ai", "reviewed_by": "Codex",
            "confidence": "medium", "note": "Đã tách theo tiêu đề/khoản/điểm và đối chiếu trích dẫn nguồn. Ngữ nghĩa để riêng; đoạn ngoài vùng chỉ là ngữ cảnh."
        }
    result["limitations"] = [
        "N02-C014/C018 đã tách theo tiêu đề/khoản/điểm; vẫn là nhãn AI cần nguồn duyệt minh bạch.",
        "Không xác nhận hiệu lực pháp luật, ý định người soạn hoặc gold căn chỉnh toàn bộ tài liệu.",
        "Không ghi đè quyết định người dùng trong trình duyệt; bản tách mới có thể được áp dụng riêng. Chưa chạy đánh giá."
    ]
    return result, annotation


def review_summary(review, digest):
    records = review["decisions"]
    events = [e for r in records.values() for e in r["events"]]
    return {"dataset_sha256": digest, "reviewed_regions": len(records), "reviewed_events": len(events),
            "label_counts": dict(Counter(label for e in events for label in e["labels"])),
            "text_changed": dict(Counter(str(e["text_changed"]) for e in events)),
            "text_changed_regions": dict(Counter(str(any(e["text_changed"] for e in r["events"])) for r in records.values())),
            "semantic_reference": {"scored": False, "meaning_changed": dict(Counter(str(e["semantic_review"]["meaning_changed"]) for e in events))},
            "compound_regions": [cid for cid, r in records.items() if r.get("needs_atomic_decomposition")],
            "decomposed_regions": {cid: len(records[cid]["events"]) for cid in TARGETS},
            "annotation_revision": REVISION, "review_origin": "ai", "contractdiff_executed": False}


if __name__ == "__main__":
    from pilot_lib import load_verified, validate_review, write_json
    root = Path(__file__).resolve().parents[1]
    data, digest = load_verified(root)
    previous = json.loads((root / "ai-review.json").read_text(encoding="utf-8"))
    backup = root / "audit/ai-review-before-n02-clauses-v1.json"
    if not backup.exists():
        write_json(backup, previous)
    review, annotation = apply_decomposition(previous, data)
    validate_review(data, digest, review)
    write_json(root / "ai-review.json", review)
    write_json(root / "ai-review-summary.json", review_summary(review, digest))
    write_json(root / "n02-decomposition.json", {"dataset_id": data["dataset_id"], "dataset_sha256": digest,
               "review_origin": "ai", "semantic_fields_scored": False, "contractdiff_executed": False, **annotation})
    print(json.dumps(review_summary(review, digest), ensure_ascii=False, indent=2))
