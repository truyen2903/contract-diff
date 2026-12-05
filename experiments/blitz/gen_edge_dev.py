#!/usr/bin/env python3
"""Generate deterministic Vietnamese contract table-diff edge-case DEV pairs (49-60)."""

from copy import deepcopy
from html import escape
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_pairs import CSS, HEADERS, ROOT, SEED, SIDES, WIDTHS, edit, oracle, schedule
from render_cairo import render

EDGE_HEADERS = {
    **HEADERS,
    "group": "Nhóm hạng mục",
    "old_note": "Ghi chú",
    "new_note": "Ghi chú",
    "role": "Vị trí nhân sự",
    "cert": "Chứng chỉ hành nghề",
    "headcount": "Số người",
    "duration": "Thời gian huy động",
}

EDGE_WIDTHS = {
    **WIDTHS,
    "group": 24,
    "old_note": 18,
    "new_note": 18,
    "role": 28,
    "cert": 32,
    "headcount": 16,
    "duration": 24,
}


def wrap_html_lines(value):
    words = value.split()
    mid = len(words) // 2
    if not mid:
        return escape(value)
    return f"{escape(' '.join(words[:mid]))}<br/>{escape(' '.join(words[mid:]))}"


def edge_table_html(table, side, row_keys):
    table_id = table["id"]
    state = table[side]
    cols = state["columns"]
    weights = table.get("widths_by_side", {}).get(side, table.get("widths", EDGE_WIDTHS))
    headers = table.get("headers", EDGE_HEADERS)
    total_weight = sum(weights[c] for c in cols)
    colgroup = "".join(f'<col style="width:{weights[c] / total_weight:.8%}"/>' for c in cols)
    header_cells = "".join(f'<th data-col="{c}">{escape(headers[c])}</th>' for c in cols)

    blank_after = set(table.get("blank_rows_after", {}).get(side, ()))
    group_banners = dict(table.get("group_banners_before", {}).get(side, ()))
    suppress_cols = set(table.get("suppress_body_cols", {}).get(side, ()))
    format_only = set(table.get("format_only", ()))
    wrap_cells = set(table.get("wrap_cells", {}).get(side, ()))

    body_rows = []
    for key in row_keys:
        if key in group_banners:
            banner = escape(group_banners[key])
            body_rows.append(f'<tr><td colspan="{len(cols)}">{banner}</td></tr>')
        cells = []
        for col in cols:
            raw = "" if col in suppress_cols else state["rows"][key][col]
            attrs = ""
            if side == "new" and (key, col) in format_only:
                attrs = ' class="emphasis"'
            rendered = wrap_html_lines(raw) if (key, col) in wrap_cells else escape(raw)
            cells.append(f'<td data-col="{col}"{attrs}>{rendered}</td>')
        body_rows.append(f'<tr data-row="{key}">{"".join(cells)}</tr>')
        if key in blank_after:
            empty_cells = "".join("<td></td>" for _ in cols)
            body_rows.append(f"<tr>{empty_cells}</tr>")

    style = table["style"][side]
    classes = " ".join(part for part in (style, "revised" if side == "new" else "") if part)
    return (
        f'<table data-table="{table_id}" class="{classes}">'
        f"<colgroup>{colgroup}</colgroup>"
        f"<thead><tr>{header_cells}</tr></thead>"
        f'<tbody>{"".join(body_rows)}</tbody></table>'
    )


def render_pages_html(pages_spec, side):
    sections = []
    total_pages = len(pages_spec)
    for page_num, elements in enumerate(pages_spec, 1):
        body = []
        for kind, payload in elements:
            if kind in ("h1", "h2", "h3", "p"):
                body.append(f"<{kind}>{escape(payload)}</{kind}>")
            elif kind == "table":
                table, row_keys = payload
                keys = table[side]["order"] if row_keys is None else row_keys
                body.append(edge_table_html(table, side, keys))
            else:
                raise ValueError(f"unsupported element kind: {kind}")
        body.append(f'<div class="number">Trang {page_num} / {total_pages}</div>')
        sections.append(f'<section class="sheet">{"".join(body)}</section>')
    css = CSS + "\n.plain th { background: none; }\n"
    return (
        '<!doctype html><html lang="vi"><head><meta charset="utf-8"/>'
        f"<style>{css}</style></head><body>{''.join(sections)}</body></html>"
    )


def single_article_pages(title, intro, table):
    return {
        side: [[
            ("h1", "PHỤ LỤC HỢP ĐỒNG KINH TẾ"),
            ("h2", f"Điều 1. {title}"),
            ("p", intro),
            ("table", (table, None)),
        ]]
        for side in SIDES
    }


def pair_49_blank_row():
    """49: Blank row accidentally inserted in the middle of a table; zero content changes."""
    table = schedule(
        "substation_spares",
        "Danh mục vật tư thay thế định kỳ trạm biến áp",
        ["item", "area", "unit", "qty", "price", "amount"],
        [
            ("Cầu chì trung thế 24kV", "Ngăn lộ đầu vào", "bộ", "3", "1.850.000", "5.550.000"),
            ("Chống sét van 18kV", "Thanh cái trung thế", "bộ", "3", "2.400.000", "7.200.000"),
            ("Đồng hồ đo dòng mặt tủ", "Cánh tủ hạ thế", "cái", "6", "420.000", "2.520.000"),
            ("Rơ le bảo vệ quá dòng", "Ngăn lộ tổng", "bộ", "1", "6.800.000", "6.800.000"),
            ("Đèn báo pha tủ phân phối", "Cánh tủ hạ thế", "bộ", "9", "95.000", "855.000"),
        ],
        blank_rows_after={"old": (), "new": ("r01",)},
    )
    pages = single_article_pages(
        table["caption"],
        "Bên B cung cấp đầy đủ vật tư dự phòng đạt tiêu chuẩn kỹ thuật trước đợt cắt điện bảo trì.",
        table,
    )
    return [table], pages


def pair_50_shifted_cell_left():
    """50: One value accidentally shifted one cell to the left in a row (two cells really change)."""
    table = schedule(
        "earthing_items",
        "Bảng khối lượng vật tư tiếp địa và phụ kiện",
        ["item", "unit", "qty", "price", "amount", "note"],
        [
            ("Cọc tiếp địa thép mạ đồng D16", "cây", "12", "310.000", "3.720.000", "Đóng sâu 2,4m"),
            ("Dây đồng trần bện M70", "m", "85", "240.000", "20.400.000", "Đi trong rãnh cáp"),
            ("Phụ kiện hàn hóa nhiệt trọn gói", "gói", "1", "", "18.500.000", "Khoán trọn gói"),
            ("Hộp kiểm tra điện trở tiếp địa", "hộp", "2", "650.000", "1.300.000", "Vỏ tôn sơn tĩnh điện"),
            ("Hóa chất giảm điện trở đất", "bao", "8", "480.000", "3.840.000", "Bao 25kg chống ẩm"),
        ],
        widths={"item": 28, "unit": 9, "qty": 10, "price": 15, "amount": 16, "note": 22},
    )
    # Value "18.500.000" accidentally shifted one cell left from amount into blank price.
    edit(table, 2, price="18.500.000", amount="")
    pages = single_article_pages(
        table["caption"],
        "Khối lượng thực tế được nghiệm thu căn cứ kết quả đo điện trở nối đất sau thi công.",
        table,
    )
    return [table], pages


def pair_51_swapped_rows_no_id():
    """51: Two rows swapped AND one number changed, table with no ID column."""
    table = schedule(
        "corridor_power",
        "Bảng khối lượng lắp đặt điện hành lang kỹ thuật",
        ["item", "area", "unit", "qty", "price"],
        [
            ("Tủ phân phối hạ thế MSB", "Phòng kỹ thuật tầng 1", "tủ", "2", "45.000.000"),
            ("Cáp đồng ngầm CU/XLPE/PVC", "Hành lang trục Bắc", "m", "160", "280.000"),
            ("Máng cáp sơn tĩnh điện 300x100", "Trục đứng kỹ thuật", "m", "85", "190.000"),
            ("Đèn chiếu sáng sự cố LED", "Lối thoát hiểm", "bộ", "24", "650.000"),
            ("Hệ thống tiếp địa an toàn", "Sân trạm ngoài trời", "hệ", "1", "18.000.000"),
        ],
    )
    table["new"]["order"] = ["r00", "r03", "r02", "r01", "r04"]
    edit(table, 1, qty="175")
    pages = single_article_pages(
        table["caption"],
        "Nhà thầu thi công lắp đặt theo đúng bản vẽ thiết kế thi công đã được Chủ đầu tư phê duyệt.",
        table,
    )
    return [table], pages


def make_twin_branch_tables():
    north = schedule(
        "branch_north",
        "Bảng danh mục vật tư nhánh cấp nước",
        ["item", "area", "unit", "qty", "price"],
        [
            ("Van bướm tay gạt DN100", "Tuyến nhánh Bắc", "cái", "6", "1.850.000"),
            ("Đồng hồ đo lưu lượng DN80", "Trạm bơm số 1", "bộ", "2", "9.400.000"),
            ("Khớp nối mềm cao su DN100", "Tuyến nhánh Bắc", "cái", "8", "620.000"),
            ("Rọ bơm inox DN100", "Bể hút trạm 1", "cái", "2", "2.300.000"),
        ],
    )
    south = schedule(
        "branch_south",
        "Bảng danh mục vật tư nhánh cấp nước",
        ["item", "area", "unit", "qty", "price"],
        [
            ("Van bướm tay gạt DN100", "Tuyến nhánh Nam", "cái", "6", "1.850.000"),
            ("Đồng hồ đo lưu lượng DN80", "Trạm bơm số 2", "bộ", "4", "9.400.000"),
            ("Khớp nối mềm cao su DN100", "Tuyến nhánh Nam", "cái", "8", "620.000"),
            ("Rọ bơm inox DN100", "Bể hút trạm 2", "cái", "3", "2.300.000"),
        ],
    )
    return north, south


def pair_52_twin_tables_swapped():
    """52: Two near-identical tables swapped in order on the page, plus one number changed."""
    north, south = make_twin_branch_tables()
    edit(north, 2, qty="10")
    pages = {
        "old": [[
            ("h1", "PHỤ LỤC HỢP ĐỒNG CẤP NƯỚC"),
            ("h2", "Điều 1. Danh mục vật tư hai tuyến ống nhánh"),
            ("p", "Hai bảng dưới đây quy định khối lượng vật tư lắp đặt cho từng tuyến ống nhánh."),
            ("h3", north["caption"]),
            ("table", (north, None)),
            ("h3", south["caption"]),
            ("table", (south, None)),
        ]],
        "new": [[
            ("h1", "PHỤ LỤC HỢP ĐỒNG CẤP NƯỚC"),
            ("h2", "Điều 1. Danh mục vật tư hai tuyến ống nhánh"),
            ("p", "Hai bảng dưới đây quy định khối lượng vật tư lắp đặt cho từng tuyến ống nhánh."),
            ("h3", south["caption"]),
            ("table", (south, None)),
            ("h3", north["caption"]),
            ("table", (north, None)),
        ]],
    }
    return [north, south], pages


def pair_53_twin_tables_moved_article():
    """53: The same two near-identical tables moved into another article, plus one cell changed."""
    north, south = make_twin_branch_tables()
    edit(south, 1, qty="5")
    pages = {
        "old": [
            [
                ("h1", "HỢP ĐỒNG CUNG CẤP VÀ LẮP ĐẶT VẬT TƯ"),
                ("h2", "Điều 1. Quy định chung về tiêu chuẩn vật tư"),
                ("p", "Toàn bộ van và phụ kiện đường ống phải mới một trăm phần trăm và chịu áp lực PN16."),
                ("h2", "Điều 2. Danh mục cấp vật tư theo tuyến"),
                ("p", "Khối lượng vật tư cấp cho hai tuyến nhánh được xác định theo hai bảng dưới đây."),
                ("h3", north["caption"]),
                ("table", (north, None)),
                ("h3", south["caption"]),
                ("table", (south, None)),
            ],
            [
                ("h2", "Điều 3. Nghiệm thu và thanh toán"),
                ("p", "Bên A thanh toán trong vòng 15 ngày làm việc kể từ ngày ký biên bản nghiệm thu chạy thử."),
                ("p", "Hồ sơ thanh toán gồm hóa đơn giá trị gia tăng, biên bản bàn giao và chứng chỉ xuất xưởng."),
            ],
        ],
        "new": [
            [
                ("h1", "HỢP ĐỒNG CUNG CẤP VÀ LẮP ĐẶT VẬT TƯ"),
                ("h2", "Điều 1. Quy định chung về tiêu chuẩn vật tư"),
                ("p", "Toàn bộ van và phụ kiện đường ống phải mới một trăm phần trăm và chịu áp lực PN16."),
                ("h2", "Điều 2. Danh mục cấp vật tư theo tuyến"),
                ("p", "Chi tiết khối lượng vật tư của hai tuyến nhánh được chuyển sang Điều 3 để phục vụ nghiệm thu."),
            ],
            [
                ("h2", "Điều 3. Nghiệm thu và thanh toán"),
                ("p", "Bên A thanh toán trong vòng 15 ngày làm việc kể từ ngày ký biên bản nghiệm thu chạy thử."),
                ("p", "Hồ sơ thanh toán gồm hóa đơn giá trị gia tăng, biên bản bàn giao và chứng chỉ xuất xưởng."),
                ("h3", north["caption"]),
                ("table", (north, None)),
                ("h3", south["caption"]),
                ("table", (south, None)),
            ],
        ],
    }
    return [north, south], pages


def pair_54_merged_group_to_repeated():
    """54: Merged group row replaced by group label repeated on every row; values unchanged."""
    grp_a = "Nhóm A - Thiết bị đóng cắt"
    grp_b = "Nhóm B - Cáp và phụ kiện"
    table = schedule(
        "switchgear_groups",
        "Bảng phân nhóm vật tư tủ điện động lực",
        ["group", "item", "unit", "qty", "price"],
        [
            (grp_a, "Máy cắt không khí ACB 1600A", "bộ", "1", "95.000.000"),
            (grp_a, "Aptomat khối MCCB 400A", "cái", "4", "8.500.000"),
            (grp_a, "Khởi động từ 3 pha 65A", "cái", "6", "1.450.000"),
            (grp_b, "Cáp đồng lực CU/XLPE 4x95", "m", "120", "640.000"),
            (grp_b, "Đầu cốt đồng ép thủy lực", "bộ", "24", "180.000"),
        ],
        group_banners_before={"old": [("r00", grp_a), ("r03", grp_b)], "new": []},
        suppress_body_cols={"old": ("group",), "new": ()},
        widths={"group": 24, "item": 32, "unit": 10, "qty": 14, "price": 20},
    )
    table["format_only"] = [(f"r{i:02}", "group") for i in range(5)]
    pages = single_article_pages(
        table["caption"],
        "Các thiết bị cùng nhóm phải đồng bộ hãng sản xuất để bảo đảm tính lắp lẫn khi vận hành.",
        table,
    )
    return [table], pages


def pair_55_swapped_columns():
    """55: Two columns swapped plus one number changed."""
    table = schedule(
        "lighting_boq",
        "Bảng khối lượng và đơn giá điện chiếu sáng",
        ["item", "area", "unit", "qty", "price", "amount"],
        [
            ("Đèn pha LED ngoài trời 150W", "Sân bãi tập kết", "bộ", "12", "1.950.000", "23.400.000"),
            ("Cột đèn thép mạ kẽm cao 8m", "Đường nội bộ", "cột", "10", "5.400.000", "54.000.000"),
            ("Ống nhựa xoắn chịu lực HDPE D65", "Rãnh cáp vỉa hè", "m", "40", "52.000", "2.080.000"),
            ("Tủ điều khiển chiếu sáng tự động", "Nhà bảo vệ chính", "tủ", "1", "14.500.000", "14.500.000"),
            ("Khung móng cột đèn M16x600", "Đường nội bộ", "bộ", "10", "680.000", "6.800.000"),
        ],
    )
    table["new"]["columns"] = ["item", "area", "unit", "price", "qty", "amount"]
    edit(table, 2, qty="45")
    pages = single_article_pages(
        table["caption"],
        "Đơn giá trên đã bao gồm chi phí vận chuyển đến chân công trình và thí nghiệm xuất xưởng.",
        table,
    )
    return [table], pages


def pair_56_multipage_borderless():
    """56: Multi-page borderless table with repeated header and page break between rows; 1 number changed on p.2."""
    items = [
        ("Quạt hướng trục phòng máy", "Tầng kỹ thuật", "bộ", "2", "12.400.000"),
        ("Quạt hút khói hành lang", "Khu trục Bắc", "bộ", "3", "15.800.000"),
        ("Ống gió tôn tráng kẽm 600x300", "Tầng hầm B1", "m2", "95", "285.000"),
        ("Ống gió mềm bảo ôn D200", "Khu văn phòng", "m", "60", "145.000"),
        ("Van chặn lửa cầu chì 72 độ", "Vách ngăn cháy", "cái", "8", "1.650.000"),
        ("Van điều chỉnh lưu lượng tay gạt", "Nhánh cấp khí", "cái", "14", "520.000"),
        ("Cửa gió khuếch tán 600x600", "Phòng họp lớn", "cái", "16", "340.000"),
        ("Cửa gió nan bầu dục hồi khí", "Sảnh tầng trệt", "cái", "12", "310.000"),
        ("Bộ lọc bụi sơ cấp khung nhôm", "Buồng xử lý không khí", "bộ", "4", "1.200.000"),
        ("Tiêu âm ống gió hộp 900mm", "Đầu đẩy quạt tổng", "bộ", "2", "3.900.000"),
        ("Khớp nối mềm chống rung bạt", "Phòng quạt mái", "cái", "6", "480.000"),
        ("Lò xo chống rung treo quạt", "Tầng hầm B1", "bộ", "20", "190.000"),
        ("Cảm biến chênh áp cầu thang", "Buồng thang thoát hiểm", "bộ", "3", "2.750.000"),
        ("Tủ biến tần điều khiển quạt", "Phòng trực PCCC", "tủ", "1", "26.500.000"),
        ("Cáp chống cháy 2x1,5mm2", "Trục thông gió", "m", "140", "38.000"),
        ("Máng treo ty ren M10 mạ kẽm", "Tầng hầm B1", "bộ", "85", "65.000"),
        ("Băng keo nhôm dán mối nối", "Kho công trường", "cuộn", "30", "85.000"),
        ("Gioăng cao su dán bích ống gió", "Tầng kỹ thuật", "cuộn", "24", "72.000"),
        ("Cửa thăm ống gió 300x300", "Hành lang tầng 2", "cái", "10", "260.000"),
        ("Chụp thông hơi che mưa ngoài trời", "Tường trục Đông", "cái", "4", "890.000"),
        ("Đồng hồ đo áp suất vi sai", "Buồng lọc khí sạch", "cái", "6", "1.450.000"),
        (" công tắc dòng chảy đường ống", "Trạm lạnh trung tâm", "bộ", "3", "1.920.000"),
        ("Bảo ôn cao su lưu hóa dày 19mm", "Nhánh cấp lạnh", "m2", "110", "215.000"),
        ("Sơn chống gỉ giá đỡ thiết bị", "Phòng máy mái", "kg", "18", "135.000"),
    ]
    items[21] = ("Công tắc dòng chảy đường ống", "Trạm lạnh trung tâm", "bộ", "3", "1.920.000")
    table = schedule(
        "ventilation_maint",
        "Biểu giá vật tư bảo trì hệ thống thông gió",
        ["item", "area", "unit", "qty", "price"],
        items,
        style={"old": "plain", "new": "plain"},
        widths={"item": 34, "area": 22, "unit": 10, "qty": 14, "price": 20},
    )
    edit(table, 20, qty="9")
    first_page_rows = [f"r{i:02}" for i in range(18)]
    second_page_rows = [f"r{i:02}" for i in range(18, 24)]
    pages = {
        side: [
            [
                ("h1", "PHỤ LỤC HỢP ĐỒNG BẢO TRÌ"),
                ("h2", f"Điều 1. {table['caption']}"),
                ("p", "Đơn giá dưới đây giữ cố định trong suốt thời hạn thực hiện hợp đồng bảo trì định kỳ."),
                ("table", (table, first_page_rows)),
            ],
            [
                ("table", (table, second_page_rows)),
            ],
        ]
        for side in SIDES
    }
    return [table], pages


def pair_57_same_header_different_column():
    """57: One column deleted and a new column inserted with the SAME header text but different content."""
    table = schedule(
        "cable_testing",
        "Danh mục cáp và thiết bị thí nghiệm cao thế",
        ["item", "area", "old_note", "unit", "qty", "price"],
        [
            ("Cáp ngầm trung thế 24kV 3x120", "Tuyến trạm Bắc", "TCVN 5935-1", "m", "250", "890.000"),
            ("Đầu cáp co nguội ngoài trời", "Cột xuất tuyến", "IEC 60502-4", "bộ", "6", "4.200.000"),
            ("Hộp nối cáp ngầm chống nước", "Hố ga cáp số 3", "IEEE 404", "bộ", "3", "7.500.000"),
            ("Ống bảo vệ cáp qua đường D160", "Nút giao nội bộ", "TCVN 7305", "m", "48", "185.000"),
            ("Băng cảnh báo cáp ngầm cao thế", "Rãnh cáp chính", "TCVN 8699", "cuộn", "5", "320.000"),
        ],
    )
    milestones = {
        "r00": "Thanh toán đợt 1",
        "r01": "Thanh toán đợt 2",
        "r02": "Nghiệm thu đóng điện",
        "r03": "Tạm ứng vật tư",
        "r04": "Giữ lại bảo hành",
    }
    table["new"]["columns"] = ["item", "area", "unit", "qty", "price", "new_note"]
    for key, row in table["new"]["rows"].items():
        row.pop("old_note")
        row["new_note"] = milestones[key]
    pages = single_article_pages(
        table["caption"],
        "Nhà thầu xuất trình đầy đủ biên bản thí nghiệm trước khi đóng điện nghiệm thu công trình.",
        table,
    )
    return [table], pages


def pair_58_split_row_redistributed():
    """58: One row split into two rows (items listed separately), values redistributed."""
    table = schedule(
        "fire_pump_room",
        "Bảng khối lượng lắp đặt thiết bị phòng bơm chữa cháy",
        ["item", "area", "unit", "qty", "price", "amount"],
        [
            ("Máy bơm chữa cháy trục ngang", "Phòng bơm cứu hỏa", "bộ", "2", "68.000.000", "136.000.000"),
            ("Van cổng DN125 và van một chiều DN125", "Cụm đầu đẩy", "bộ", "6", "4.500.000", "27.000.000"),
            ("Bình tích áp màng 300 lít", "Phòng bơm cứu hỏa", "bình", "1", "19.500.000", "19.500.000"),
            ("Tủ điều khiển bơm chữa cháy", "Phòng trực kỹ thuật", "tủ", "1", "34.000.000", "34.000.000"),
        ],
        widths={"item": 30, "area": 18, "unit": 8, "qty": 10, "price": 16, "amount": 18},
    )
    new = table["new"]
    del new["rows"]["r01"]
    new["rows"]["r01a"] = {
        "item": "Van cổng DN125",
        "area": "Cụm đầu đẩy",
        "unit": "bộ",
        "qty": "4",
        "price": "4.800.000",
        "amount": "19.200.000",
    }
    new["rows"]["r01b"] = {
        "item": "Van một chiều DN125",
        "area": "Cụm đầu đẩy",
        "unit": "bộ",
        "qty": "2",
        "price": "3.900.000",
        "amount": "7.800.000",
    }
    new["order"] = ["r00", "r01a", "r01b", "r02", "r03"]
    pages = single_article_pages(
        table["caption"],
        "Thiết bị phòng cháy chữa cháy phải có tem kiểm định của cơ quan chức năng trước khi lắp đặt.",
        table,
    )
    return [table], pages


def pair_59_unrelated_table_replacement():
    """59 (extra): 4-col equipment table replaced in same article by unrelated 4-col staffing table."""
    retired_equip = schedule(
        "retired_equip",
        "Phụ lục thực hiện gói thầu tại công trường",
        ["item", "unit", "qty", "price"],
        [
            ("Máy hàn ống nhiệt tự động", "máy", "2", "18.500.000"),
            ("Máy thử áp lực đường ống điện", "bộ", "1", "14.200.000"),
            ("Bộ tời nâng hạ vật tư giếng", "bộ", "3", "9.600.000"),
            ("Máy cắt bê tông mặt đường", "máy", "2", "11.800.000"),
        ],
        widths={"item": 38, "unit": 14, "qty": 18, "price": 30},
    )
    introduced_staff = schedule(
        "introduced_staff",
        "Phụ lục thực hiện gói thầu tại công trường",
        ["role", "cert", "headcount", "duration"],
        [
            ("Chỉ huy trưởng công trường", "Hạng II cấp thoát nước", "1 người", "Toàn thời gian"),
            ("Kỹ sư giám sát lắp đặt điện", "Chứng chỉ an toàn bậc 4", "2 người", "Theo đợt lắp máy"),
            ("Cán bộ chuyên trách an toàn", "Chứng nhận huấn luyện nhóm 2", "1 người", "Suốt kỳ thi công"),
            ("Kỹ thuật viên thí nghiệm hiệu chỉnh", "Chứng chỉ vận hành trạm", "2 người", "Giai đoạn chạy thử"),
        ],
    )
    pages = {
        "old": [[
            ("h1", "PHỤ LỤC HỢP ĐỒNG THI CÔNG"),
            ("h2", "Điều 1. Nguồn lực huy động thực hiện gói thầu"),
            ("p", "Bên B cam kết bố trí đầy đủ nguồn lực theo bảng kê chi tiết dưới đây."),
            ("table", (retired_equip, None)),
        ]],
        "new": [[
            ("h1", "PHỤ LỤC HỢP ĐỒNG THI CÔNG"),
            ("h2", "Điều 1. Nguồn lực huy động thực hiện gói thầu"),
            ("p", "Bên B cam kết bố trí đầy đủ nguồn lực theo bảng kê chi tiết dưới đây."),
            ("table", (introduced_staff, None)),
        ]],
    }
    return [retired_equip, introduced_staff], pages


def pair_60_column_width_reflow():
    """60 (extra): Column widths redistributed flipping multi-line wraps between columns + 1 number changed."""
    table = schedule(
        "wastewater_pumps",
        "Bảng thiết bị trạm xử lý nước thải tập trung",
        ["item", "area", "unit", "qty", "price", "note"],
        [
            (
                "Máy bơm chìm nước thải thân gang cánh hở",
                "Bể điều hòa",
                "bộ",
                "2",
                "28.500.000",
                "Kèm khớp nối nhanh chân đế tự động",
            ),
            (
                "Máy thổi khí cạn ba thùy giảm âm đồng bộ",
                "Bể sinh học hiếu khí",
                "bộ",
                "2",
                "42.000.000",
                "Đã gồm vỏ cách âm và van an toàn",
            ),
            (
                "Đĩa phân phối khí tinh màng đàn hồi EPDM",
                "Đáy bể hiếu khí",
                "cái",
                "4",
                "460.000",
                "Bao gồm khớp nối ren trong chống rò khí",
            ),
            (
                "Bơm định lượng hóa chất màng cơ khí chính xác",
                "Nhà pha hóa chất",
                "bộ",
                "3",
                "9.800.000",
                "Kèm van lupe hút và van châm đầu đẩy",
            ),
        ],
        widths_by_side={
            "old": {"item": 18, "area": 15, "unit": 8, "qty": 9, "price": 15, "note": 35},
            "new": {"item": 36, "area": 15, "unit": 8, "qty": 9, "price": 15, "note": 17},
        },
    )
    edit(table, 2, qty="6")
    table["format_only"] = [
        *( (f"r{i:02}", "item") for i in range(4) ),
        *( (f"r{i:02}", "note") for i in range(4) ),
    ]
    pages = single_article_pages(
        table["caption"],
        "Thiết bị cung cấp phải phù hợp môi trường nước thải ăn mòn và vận hành liên tục 24 giờ.",
        table,
    )
    return [table], pages


EDGE_PAIRS = (
    (49, "dong-trong-giua-bang", pair_49_blank_row),
    (50, "lech-mot-o-sang-trai", pair_50_shifted_cell_left),
    (51, "doi-cho-hai-dong-khong-ma", pair_51_swapped_rows_no_id),
    (52, "doi-cho-hai-bang-gan-giong", pair_52_twin_tables_swapped),
    (53, "chuyen-dieu-hai-bang-gan-giong", pair_53_twin_tables_moved_article),
    (54, "gop-nhom-thay-bang-lap-nhan", pair_54_merged_group_to_repeated),
    (55, "doi-cho-hai-cot", pair_55_swapped_columns),
    (56, "bang-khong-vien-ngat-trang", pair_56_multipage_borderless),
    (57, "xoa-cot-them-cot-cung-tieu-de", pair_57_same_header_different_column),
    (58, "tach-mot-dong-thanh-hai", pair_58_split_row_redistributed),
    (59, "thay-bang-khac-loai-cung-dieu", pair_59_unrelated_table_replacement),
    (60, "thay-doi-do-rong-cot-xuong-dong", pair_60_column_width_reflow),
)


def positions_from_pages(pages):
    result = {}
    for side in SIDES:
        seen = []
        for sheet in pages[side]:
            for kind, payload in sheet:
                if kind == "table":
                    table_id = payload[0]["id"]
                    if table_id not in seen:
                        seen.append(table_id)
        result[side] = seen
    return result


def emit_edge_pair(number, slug, scenario):
    pair_id = f"{number:02d}-{slug}"
    tables, pages = scenario()
    positions = positions_from_pages(pages)
    prepared = []
    for table in tables:
        entry = deepcopy(table)
        for side in SIDES:
            if entry["id"] not in positions[side]:
                entry[side] = {"columns": [], "rows": {}, "order": []}
        prepared.append(entry)

    truth = {
        "schema_version": 1,
        "pair": pair_id,
        "seed": SEED + number - 1,
        "holdout": False,
        "split": "dev5",
        "renderer": "cairo",
        "tables": [oracle(table, positions) for table in prepared],
        "layout": {},
    }

    pair_dir = ROOT / "pairs" / pair_id
    pair_dir.mkdir(parents=True, exist_ok=True)
    for side in SIDES:
        html = render_pages_html(pages[side], side)
        panels = render(html, pair_dir / f"{side}.pdf")
        for panel in panels:
            if panel["box"][3] >= 550:
                raise ValueError(f"{pair_id} {side} page {panel['page']} crosses the page footer ({panel['box'][3]})")
            panel["rows"] = [row for row in panel["rows"] if row["row"] is not None]
        truth["layout"][side] = panels

    truth_dir = ROOT / "ground_truth"
    truth_dir.mkdir(exist_ok=True)
    (truth_dir / f"{pair_id}.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(pair_id)
    return pair_id


def main():
    for number, slug, scenario in EDGE_PAIRS:
        emit_edge_pair(number, slug, scenario)


if __name__ == "__main__":
    main()
