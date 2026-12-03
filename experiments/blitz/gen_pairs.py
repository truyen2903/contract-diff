#!/usr/bin/env python3
"""Generate Vietnamese contract PDFs and an engine-independent edit oracle."""

import argparse
from copy import deepcopy
from html import escape
import json
import os
from pathlib import Path
import random
import re
import tempfile

ROOT = Path(__file__).resolve().parent
SEED = 20261204
KINDS = ("numeric", "text", "added", "deleted")
SIDES = ("old", "new")
NUMBER = re.compile(r"-?\d[\d.,]*(?:\s*%)?")
PROFILES = (
    ("khoi-luong-tram-bom", "Cải tạo trạm bơm", "Máy bơm ly tâm", "Van một chiều", False),
    ("bao-gia-hvac", "Lắp đặt hệ thống thông gió", "Quạt hướng trục", "Ống gió vuông", False),
    ("tien-do-cau", "Thi công cầu dân sinh", "Nghiệm thu giai đoạn", "Tạm ứng thi công", False),
    ("duong-ong", "Thay thế tuyến ống cấp nước", "Ống HDPE", "Khớp nối mềm", False),
    ("bao-tri-dien", "Bảo trì tủ điện phân phối", "Kiểm tra tủ điện", "Đo điện trở đất", False),
    ("holdout-mat-duong", "Sửa chữa mặt đường", "Bê tông nhựa", "Tưới nhựa dính bám", True),
    ("holdout-may-phat", "Cung cấp máy phát dự phòng", "Máy phát điện", "Bộ chuyển nguồn", True),
    ("holdout-tien-do-xuong", "Mở rộng nhà xưởng", "Nghiệm thu giai đoạn", "Tạm ứng thi công", True),
)
HEADERS = {
    "item": "Hạng mục", "area": "Vị trí", "qty": "Khối lượng", "price": "Đơn giá",
    "amount": "Thành tiền", "pct": "Tỷ lệ", "currency": "Tiền tệ", "unit": "ĐVT",
    "note": "Ghi chú", "term": "Hạn giao",
}
BASE_COLS = list(HEADERS)[:-1]
WIDTHS = {"item": 16, "area": 11, "qty": 8, "price": 12, "amount": 13,
          "pct": 7, "currency": 7, "unit": 7, "note": 19, "term": 14}
PAYMENT_COLUMNS = ["item", "area", "amount", "pct", "currency"]
AREAS = ("Khu A", "Khu B", "Khu C", "Khu D", "Khu E", "Khu F", "Khu G", "Khu H")
PHASES = ("Thi công phần móng", "Lắp đặt thiết bị", "Chạy thử liên động",
          "Bàn giao công trình", "Giữ lại bảo hành")


def canonical(value):
    return " ".join(value.split()) if value is not None else None


def change_kind(old, new):
    if old is None:
        return "added"
    if new is None:
        return "deleted"
    present = [value for value in (old, new) if value]
    return "numeric" if present and all(NUMBER.fullmatch(value) for value in present) else "text"


def money(value):
    return f"{value:,}".replace(",", ".")


def make_rows(profile, rng):
    _, _, main, extra, _ = profile
    payment = main == "Nghiệm thu giai đoạn"
    items = (main, extra, "Quyết toán đợt cuối") if payment else (main, extra, "Nhân công lắp đặt")
    rows = {}
    for i in range(21):
        qty = 1 if payment else rng.randrange(2, 39)
        price = rng.randrange(20, 170) * (1_000_000 if payment else 10_000)
        rows[f"r{i:02}"] = {
            "item": items[i % len(items)], "area": AREAS[i // len(items)],
            "unit": "đợt" if payment else ("công" if i % 3 == 2 else "bộ"),
            "qty": str(qty), "price": money(price), "amount": money(qty * price),
            "pct": "5%" if payment else "8%", "currency": "VND",
            "note": ("Theo biên bản nghiệm thu" if payment else "Đã gồm vận chuyển"),
        }
    # A vertically merged location and an intentionally empty note.
    rows["r00"]["price"] = "-250.000"
    rows["r00"]["amount"] = money(-250_000 * int(rows["r00"]["qty"]))
    rows["r05"]["unit"] = ""
    return rows


def make_tables(profile, index, rng):
    rows = make_rows(profile, rng)
    new_rows = deepcopy(rows)
    changed_qty = int(rows["r00"]["qty"]) + 2 + index
    new_price = -275_000 - 1000 * index
    new_rows["r00"].update(qty=str(changed_qty), price=money(new_price),
                           amount=money(changed_qty * new_price), pct="10%", unit="lô")
    new_rows["r03"].update(price="1.250", amount=money(int(rows["r03"]["qty"]) * 1250), currency="USD")
    new_rows["r04"]["item"] += " đã kiểm định"
    new_rows["r05"]["unit"] = "ca"
    del new_rows["r06"]
    new_rows["r21"] = dict(rows["r08"], item="Hồ sơ hoàn công", area="Khu H",
                          qty="1", unit="bộ", price="450.000", amount="450.000")
    new_cols = ["item", "area", "unit", "price", "qty", "amount", "pct", "currency", "term"]
    if index % 2:
        new_cols[2:6] = ["amount", "qty", "price", "unit"]
    for row in new_rows.values():
        row["term"] = f"{15 + index} ngày"
    old_order = list(rows)
    tail = old_order[3:].copy()
    tail.remove("r06")
    rng.shuffle(tail)
    new_order = ["r01", "r00", "r02", *tail[:4], "r21", *tail[4:]]
    # Panels are physical continuations of a single logical schedule.
    old_cut, new_cut = 9 + index % 3, 11 - index % 3
    caption = ("Tiến độ thanh toán theo hạng mục" if profile[2] == "Nghiệm thu giai đoạn"
               else ("Bảng khối lượng và đơn giá" if index % 2 == 0 else "Bảng báo giá cung cấp dịch vụ"))
    tables = [{
        "id": "scope", "caption": caption, "noisy": True,
        "old": {"columns": BASE_COLS, "rows": rows, "order": old_order,
                "panels": [old_order[:old_cut], old_order[old_cut:]]},
        "new": {"columns": new_cols, "rows": new_rows, "order": new_order,
                "panels": [new_order[:new_cut], new_order[new_cut:]]},
        "format_only": [("r02", "item"), ("r07", "item")],
    }]
    # Near-identical schedules with the same caption and row labels. Their
    # distinct amounts and adjoining prose are the only visible distinctions.
    for table_id, zone, spread in (("stage_a", "khu phía Đông", 0), ("stage_b", "khu phía Tây", 90_000)):
        schedule = {
            f"p{i}": {"item": phase, "area": "Theo hồ sơ", "amount": money(500_000 * (i + 1) + spread),
                      "pct": f"{15 + i * 5}%", "currency": "VND"}
            for i, phase in enumerate(PHASES)
        }
        revised = deepcopy(schedule)
        if table_id == "stage_a":
            revised["p2"]["amount"] = money(1_575_000 + index * 1000)
            revised["p2"]["pct"] = "28%"
        order = list(schedule)
        tables.append({
            "id": table_id, "caption": "Tiến độ thanh toán", "zone": zone, "noisy": False,
            "old": {"columns": PAYMENT_COLUMNS, "rows": schedule, "order": order},
            "new": {"columns": PAYMENT_COLUMNS, "rows": revised, "order": order},
            "format_only": [("p1", "item")],
        })
    return tables


def index_mapping(old, new, name):
    old_indices = {key: i for i, key in enumerate(old)}
    new_indices = {key: i for i, key in enumerate(new)}
    return [{name: key, "old_index": old_indices.get(key), "new_index": new_indices.get(key)}
            for key in dict.fromkeys([*old, *new])]


def oracle(table, positions):
    table_id = table["id"]
    old, new = (table[side] for side in SIDES)
    row_map = index_mapping(old["order"], new["order"], "row")
    col_map = index_mapping(old["columns"], new["columns"], "column")
    changes, non_changes = [], []
    for row in row_map:
        key = row["row"]
        for col in col_map:
            column = col["column"]
            values = {
                side: canonical(table[side]["rows"][key][column])
                if row[f"{side}_index"] is not None and col[f"{side}_index"] is not None else None
                for side in SIDES
            }
            if values["old"] is None and values["new"] is None:
                continue
            entry = {"table": table_id, "row": key, "column": column, **values,
                     "old_row_index": row["old_index"], "new_row_index": row["new_index"]}
            if values["old"] == values["new"]:
                non_changes.append({**entry, "formatting_only": (key, column) in table["format_only"]})
            elif any(values.values()):
                changes.append({**entry, "kind": change_kind(**values)})
    return {"id": table_id, "table_mapping": {
                side: {"id": table_id, "index": positions[side].index(table_id)}
                if table_id in positions[side] else {"id": None, "index": None}
                for side in SIDES
            }, "row_mapping": row_map, "column_mapping": col_map,
            "expected_changes": changes, "expected_non_changes": non_changes}


CSS = """
@page { size: 1120px 790px; margin: 0; }
* { box-sizing: border-box; }
body { width: 1120px; margin: 0; font: 14px Arial, sans-serif; color: #182433; }
.sheet { width: 1120px; height: 790px; padding: 40px 55px; break-after: page; position: relative; }
.sheet:last-child { break-after: auto; }
h1 { margin: 8px 0; font-size: 23px; }
h2 { margin: 12px 0 7px; font-size: 17px; }
h3 { margin: 10px 0 5px; font-size: 15px; }
p { margin: 5px 0 12px; }
table { width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 13px; }
tr { break-inside: avoid; }
td, th { text-align: left; vertical-align: top; padding: 4px 9px; line-height: 16px; }
th { font-weight: 700; background: #e7edf3; }
.ruled td, .ruled th { border: 1px solid #ccd4dd; }
.revised th { background: #e9eee5; }
.emphasis { font-style: italic; color: #234c42; }
.number { position: absolute; bottom: 25px; right: 55px; font-size: 12px; }
"""


def table_html(table, side, row_keys, index):
    table_id = table["id"]
    values = table[side]
    cols = values["columns"]
    weights = table.get("widths", WIDTHS)
    widths = "".join(f'<col style="width:{weights[c] / sum(weights[k] for k in cols):.8%}"/>' for c in cols)

    def header(column, extra=""):
        return f'<th data-col="{column}" {extra}>{table.get("headers", HEADERS)[column]}</th>'

    if table["noisy"]:
        group_end = 6
        header_rows = ("<tr>" + "".join(header(c, 'rowspan="2"') for c in cols[:2])
                       + '<th colspan="4">Chi tiết khối lượng và giá trị</th>'
                       + "".join(header(c, 'rowspan="2"') for c in cols[group_end:]) + "</tr>"
                       + "<tr>" + "".join(header(c) for c in cols[2:group_end]) + "</tr>")
    else:
        header_rows = "<tr>" + "".join(header(c) for c in cols) + "</tr>"
    records = []
    for n, key in enumerate(row_keys):
        cells = []
        for c in cols:
            merged = table["noisy"] and c == "area" and set(row_keys[:2]) == {"r00", "r01"}
            if merged and n == 1:
                continue
            attrs = ' rowspan="2"' if merged and n == 0 else ""
            value = escape(values["rows"][key][c])
            if side == "new" and (key, c) in table["format_only"]:
                attrs += ' class="emphasis"'
            if (table["noisy"] and ((side == "old" and (key, c) == ("r04", "item"))
                                    or (side == "new" and (key, c) in table["format_only"]))) or (
                    side == "new" and (key, c) in table.get("wrap_revised", ())):
                value = value.replace(" ", "<br/>", 1)
            if (key, c) in table.get("multiline", ()):
                value = value.replace("\n", "<br/>")
            cells.append(f'<td data-col="{c}"{attrs}>{value}</td>')
        records.append(f'<tr data-row="{key}">{"".join(cells)}</tr>')
    style = "ruled" if table["noisy"] and (index + (side == "new")) % 2 else ""
    if "style" in table:
        style = table["style"][side]
    revision = "revised" if side == "new" else ""
    return (f'<table data-table="{table_id}" class="{style} {revision}"><colgroup>{widths}</colgroup>'
            f'<thead>{header_rows}</thead><tbody>{"".join(records)}</tbody></table>')


def document(profile, tables, positions, side, index):
    _, project, _, _, _ = profile
    scope = tables[0]
    first, second = scope[side]["panels"]
    sections = [
        "<h1>HỢP ĐỒNG KINH TẾ</h1>"
        f"<p>Công trình: {escape(project)} tại địa bàn tỉnh Quảng Nam.</p>"
        f"<h2>Điều 1. {scope['caption']}</h2>"
        "<p>Bên B cung cấp nhân lực, thiết bị và hồ sơ nghiệm thu theo phạm vi dưới đây.</p>"
        + table_html(scope, side, first, index),
        "<p>Tiếp theo phụ lục. Các đơn giá chỉ áp dụng cho khối lượng đã nghiệm thu.</p>"
        + table_html(scope, side, second, index)
        + "<p>Khối lượng phát sinh được xác nhận bằng biên bản có chữ ký của hai bên.</p>",
    ]
    schedules = ["<h2>Điều 2. Điều kiện thanh toán</h2>"
                 "<p>Bên A chuyển khoản trong vòng 15 ngày kể từ ngày nhận đủ chứng từ hợp lệ.</p>"]
    for table_id in positions[side][1:]:
        table = next(t for t in tables if t["id"] == table_id)
        schedules += [f"<h3>{table['caption']}</h3>"
                      f"<p>Áp dụng cho khối lượng thực hiện tại {table['zone']} của công trình.</p>",
                      table_html(table, side, table[side]["order"], index)]
    schedules.append("<p>Hồ sơ quyết toán được lập sau khi hai bên ký biên bản bàn giao công trình.</p>")
    sections.append("".join(schedules))
    sheets = "".join(f'<section class="sheet">{body}<div class="number">Trang {i} / 3</div></section>'
                     for i, body in enumerate(sections, 1))
    return f'<!doctype html><html lang="vi"><head><meta charset="utf-8"/><style>{CSS}</style></head><body>{sheets}</body></html>'


# Grounding coordinates are print DOM measurements. CSS px convert to PDF points at 72/96.
MEASURE = """() => [...document.querySelectorAll('.sheet')].flatMap((sheet, index) => {
    const origin = sheet.getBoundingClientRect();
    const box = element => {
        const rect = element.getBoundingClientRect();
        return [rect.left - origin.left, rect.top - origin.top,
                rect.right - origin.left, rect.bottom - origin.top].map(value => value * .75);
    };
    return [...sheet.querySelectorAll('table')].map(table => ({
        table: table.dataset.table,
        page: index + 1,
        box: box(table),
        rows: [...table.tBodies[0].rows].map(row => ({row: row.dataset.row, box: box(row)})),
        columns: Object.fromEntries([...table.querySelectorAll('th[data-col]')].map(cell => {
            const [left, , right] = box(cell);
            return [cell.dataset.col, [left, right]];
        })),
        header_bottom: box(table.tHead)[3]
    }));
})"""


def render_playwright(page, html, target):
    page.set_content(html)
    page.evaluate("document.fonts.ready")
    layout = page.evaluate(MEASURE)
    page.pdf(path=target, prefer_css_page_size=True, print_background=True)
    # Chromium supplies wall-clock metadata. Normalize its fixed-width UTC fields.
    pdf = target.read_bytes()
    target.write_bytes(re.sub(rb"(/(?:CreationDate|ModDate) \(D:)\d{14}(?=[+-Z])",
                              rb"\g<1>20261204000000", pdf))
    return layout


def schedule(table_id, caption, columns, records, **layout):
    rows = {f"r{i:02}": dict(zip(columns, record, strict=True)) for i, record in enumerate(records)}
    old = {"columns": columns, "rows": rows, "order": list(rows)}
    return {"id": table_id, "caption": caption, "noisy": False, "format_only": [],
            "style": dict.fromkeys(SIDES, "ruled"), "old": old, "new": deepcopy(old), **layout}


def edit(table, row, **values):
    table["new"]["rows"][f"r{row:02}"].update(values)


def calibration():
    table = schedule("calibration", "Lịch hiệu chuẩn thiết bị", ["item", "area", "term"], [
        ("Máy đo áp lực", "Trạm phía Bắc", "Ngày 12 tháng 3"),
        ("Cân điện tử", "Kho vật tư", "Ngày 15 tháng 3"),
        ("Máy đo độ ẩm", "Phòng thí nghiệm", "Ngày 19 tháng 3"),
        ("Thước đo laser", "Xưởng gia công", "Ngày 21 tháng 3"),
    ], style={"old": "ruled", "new": ""})
    table["format_only"] = [("r00", "item"), ("r02", "term")]
    table["wrap_revised"] = table["format_only"]
    return [[table]], [[table]]


def dispatch():
    table = schedule("dispatch", "Danh mục giao nhận", ["item", "area", "qty", "unit", "note", "price"], [
        ("Vải địa kỹ thuật", "Kho Đông", "620", "m2", "Có chứng chỉ", "48.000"),
        ("Bu lông neo", "Kho Tây", "240", "bộ", "Mạ kẽm", "65.000"),
        ("Cát đệm", "Bãi số Một", "700", "kg", "Đóng bao", "9.000"),
        ("Sơn chống gỉ", "Kho Nam", "130", "kg", "Màu xám", "92.000"),
        ("Gioăng cao su", "Kho Bắc", "55", "bộ", "Loại chịu nhiệt", "68.000"),
    ])
    new = table["new"]
    del new["rows"]["r02"]
    new["rows"]["r05"] = dict(item="Băng chống thấm", area="Kho Đông", qty="75", unit="cuộn",
                              price="32.000", term="Ngày 18")
    new["order"] = ["r03", "r00", "r05", "r04", "r01"]
    new["columns"] = ["item", "qty", "unit", "term", "price", "area"]
    for key, row in new["rows"].items():
        row.pop("note", None)
        row["term"] = "Ngày 14" if key == "r03" else "Ngày 18"
    edit(table, 0, qty="680")
    control = schedule("inspection", "Điểm kiểm tra trước khi xuất kho", ["item", "area", "note"], [
        ("Độ kín", "Bàn thử", "Lưu phiếu thử"),
        ("Độ ẩm", "Buồng sấy", "Lưu biểu đồ"),
        ("Ngoại quan", "Khu đóng gói", "Chụp ảnh"),
    ])
    return [[table, control]], [[table, control]]


PROSE = (
    "Bên giao phải cung cấp nhật ký vận hành và hồ sơ kiểm tra cho bên nhận trước khi mở kho. "
    "Người phụ trách kho đối chiếu các kiện hàng theo phiếu giao nhận đã được hai bên ký xác nhận. "
    "Trong thời gian chờ xử lý, vật tư được bảo quản ở nơi khô ráo, có thông gió và có người giám sát. "
    "Nếu phát hiện sai sót, hai bên lập biên bản tại hiện trường và ghi đầy đủ ý kiến của người chứng kiến."
)


def warehouses():
    tables = []
    for i, zone in enumerate(("Đông", "Tây", "Nam")):
        table = schedule(f"warehouse_{i}", "Định mức dự trữ", ["item", "qty", "unit", "note"], [
            ("Dây hàn", "80", "kg", "Để nơi khô"),
            ("Tấm lót", str(240 + i), "m2", "Xếp trên giá"),
            ("Màng phủ", "60", "cuộn", "Tránh nắng"),
        ], intro=[f"Phạm vi áp dụng là kho phía {zone}.", PROSE])
        tables.append(table)
    east, west, south = tables
    edit(west, 1, qty="255")
    duplicate = schedule("shifts", "Đăng ký ca bốc xếp", ["item", "area", "qty", "unit"], [
        ("Bốc xếp", "Sân ga", "8", "giờ"),
        ("Bốc xếp", "Sân ga", "8", "giờ"),
        ("Bốc xếp", "Sân ga", "8", "giờ"),
        ("Kiểm đếm", "Cổng sau", "3", "giờ"),
        ("Dọn kho", "Nhà phụ", "2", "giờ"),
    ], style=dict.fromkeys(SIDES, "plain"), intro=[PROSE])
    edit(duplicate, 2, qty="10")
    duplicate["new"]["order"] = ["r02", "r01", "r03", "r00", "r04"]
    return [[east, west], [south, duplicate]], [[south, west], [east, duplicate]]


def replacement():
    retired = schedule("retired", "Hạn mức bảo lãnh nhập khẩu", ["item", "pct", "currency"], [
        ("Máy nén khí", "15%", "USD"), ("Băng tải", "20%", "EUR"), ("Van áp suất", "25%", "JPY"),
    ])
    introduced = schedule("introduced", "Lịch kiểm tra nước mặt", ["area", "term", "note", "unit"], [
        ("Suối Tràm", "Tháng sáu", "Đo độ đục", "NTU"),
        ("Hồ Bạc", "Tháng tám", "Đo nồng độ", "mg/l"),
        ("Bến Nam", "Tháng chín", "Đo độ dẫn", "µS/cm"),
    ])
    return retired, introduced


def settlement():
    columns = ["item", "area", "qty", "price", "amount", "pct",
               "currency", "unit", "note", "term", "tax", "net"]
    labels = {**HEADERS, "tax": "Thuế", "net": "Còn lại"}
    ledger = schedule("ledger", "Đối soát chi phí đa tiền tệ", columns, [
        ("Lớp phủ", "Kho A", "840", "1.460,20", "1.234.567,89", "12,5%", "VND", "m2",
         "Đã ký", "Tháng 3", "5%", "300.000"),
        ("Bột lọc", "Kho B", "75", "16,460.91", "1,234,567.89", "8%", "USD", "kg",
         "", "Tháng 4", "0%", "250,000"),
        ("Chiết khấu", "Kho C", "1", "(1.000)", "(1.000)", "5%", "VND", "lô",
         "Chờ duyệt", "Tháng 5", "6%", "(500)"),
    ], headers=labels, widths={
        "item": 1.15, "area": .9, "qty": 1.05, "price": 1.15, "amount": 1.4, "pct": .8,
        "currency": .75, "unit": .65, "note": 1.1, "term": 1.05, "tax": .7, "net": 1.05,
    })
    edit(ledger, 0, amount="1.345.678,90", pct="13,5%")
    edit(ledger, 1, amount="1,250,567.89", note="Đã duyệt")
    edit(ledger, 2, price="(1.250)", note="")
    memo = schedule("trial", "Điều kiện nghiệm thu tại chỗ", ["item", "area", "qty", "unit", "price", "note"], [
        ("Chạy thử có tải", "Khu A", "2", "lần", "80.000",
         "Thời gian chạy thử tối thiểu là 120 phút\ntrước khi ghi nhận áp lực ổn định."),
        ("Chạy thử nguội", "Khu A", "2", "lần", "60.000", "Giữ van mở khi thử."),
        ("Đo áp lực", "Khu B", "4", "lần", "55.000", "Ghi đủ kết quả đo."),
    ], noisy=True, multiline=[("r00", "note")],
       widths={"item": 20, "area": 10, "qty": 10, "unit": 8, "price": 12, "note": 40})
    edit(memo, 0, note=memo["old"]["rows"]["r00"]["note"].replace("120", "150"))
    retired, introduced = replacement()
    return [[ledger], [memo, retired]], [[ledger], [memo, introduced]]


def instruments():
    pressure = schedule("pressure", "Thiết bị đo áp suất", ["item", "area", "qty", "note"], [
        ("Đồng hồ cơ", "Tuyến chính", "8", "Có tem"),
        ("Bộ truyền áp", "Tuyến hồi", "3", "Có tem"),
        ("Van lấy mẫu", "Tuyến phụ", "4", "Niêm phong"),
    ])
    edit(pressure, 2, note="Đã mở niêm phong")
    thermal = schedule("thermal", "Thiết bị đo nhiệt", ["item", "unit", "qty"], [
        ("Cảm biến nhiệt", "bộ", "14"), ("Dây bù", "m", "80"), ("Ống bảo vệ", "ống", "14"),
    ])
    thermal["new"]["order"] = ["r02", "r01", "r00"]
    flow = schedule("flow", "Thiết bị đo lưu lượng", ["item", "area", "unit", "qty", "price"], [
        ("Lưu lượng kế điện từ", "Ống trục", "bộ", "2", "8.000.000"),
        ("Đầu đo siêu âm", "Ống nhánh", "bộ", "6", "2.450.000"),
        ("Bộ ghi xung", "Bể chứa", "cái", "1", "950.000"),
    ])
    edit(flow, 1, qty="8", price="2.410.000")
    spares = schedule("spares", "Vật tư dự phòng", ["item", "qty", "unit", "note"], [
        ("Đệm cao su", "10", "bộ", ""), ("Vòng kẹp", "34", "cái", "Thép"), ("Hộp nối", "3", "hộp", "Nhựa"),
    ], style=dict.fromkeys(SIDES, "plain"))
    edit(spares, 0, note="Chịu nhiệt")
    service = schedule("service", "Hỗ trợ vận hành", ["item", "area", "term"], [
        ("Đào tạo kỹ thuật", "Hội trường", "Tháng tư"),
        ("Hỗ trợ từ xa", "Phòng trực", "Tháng năm"),
        ("Khảo sát lần cuối", "Hiện trường", "Tháng sáu"),
    ])
    return [[pressure, thermal, flow], [spares, service]], [[pressure, flow, thermal], [spares, service]]


def sampling():
    table = schedule("sampling", "Lịch lấy mẫu hằng kỳ", ["item", "area", "qty", "unit", "term"], [
        (f"Mẫu {site}", f"Tuyến {route}", str(3 + i % 5), "chai", f"Tuần {i + 1}")
        for i, (site, route) in enumerate(zip(
            ("Cửa Đá", "Đập Gỗ", "Cầu Bắc", "Bến Hạ", "Khe Cạn", "Suối Ngang", "Giếng Cũ", "Bãi Tằm",
             "Đầm Sen", "Bến Tre", "Hồ Mới", "Cầu Đỏ", "Cống Tây", "Gò Sỏi", "Bãi Cát", "Đồng Tràm",
             "Đê Nam", "Vũng Lau", "Đồi Sim", "Khe Rêu", "Đập Mía", "Suối Đục", "Cửa Sắt", "Cầu Mây"),
            "ABCDEFGHABCDEFGHABCDEFGH",
        ))
    ])
    for row, qty in ((2, "12"), (9, "16"), (18, "11"), (23, "15")):
        edit(table, row, qty=qty)
    table["old"]["panels"] = [table["old"]["order"][i:i + 8] for i in (0, 8, 16)]
    new = table["new"]["order"]
    table["new"]["panels"] = [new[:7], new[7:17], new[17:]]
    return [[table], [table], [table]], [[table], [table], [table]]


def transfers():
    register = schedule("handover", "Phân công bàn giao", ["item", "area", "qty", "note"], [
        ("Nhanh", "Cổng ngoài", "2", "Kiểm tra niêm phong"),
        ("Nhanh", "Cổng ngoài", "2", "Kiểm tra niêm phong"),
        ("Nhanh", "Cổng ngoài", "2", "Kiểm tra niêm phong"),
        ("Thường", "Cổng phụ", "4", "Đối chiếu sổ"),
        ("Lưu kho", "Sân trong", "6", ""),
    ], style=dict.fromkeys(SIDES, "plain"), intro=[PROSE])
    edit(register, 3, note="")
    edit(register, 4, note="Dán nhãn")
    notice = schedule("notice", "Lịch thông báo", ["item", "term", "note"], [
        ("Báo bên vận tải", "Ngày mai", "Văn bản"),
        ("Báo đội bảo vệ", "Sáng thứ năm", "Gọi điện"),
        ("Báo kho vật tư", "Chiều thứ sáu", "Thư điện tử"),
    ])
    notice["format_only"] = notice["wrap_revised"] = [("r00", "item"), ("r01", "term")]
    return [[register, notice]], [[register, notice]]


def acceptance():
    retired = schedule("paints", "Bảng phối màu sơn", ["item", "area", "note"], [
        ("Sơn lót xám", "Cấu kiện A", "Lớp mỏng"),
        ("Sơn phủ xanh", "Cấu kiện B", "Hai lớp"),
        ("Sơn lót trắng", "Cấu kiện C", "Một lớp"),
    ])
    introduced = schedule("noise", "Ngưỡng tiếng ồn cho phép", ["area", "term", "qty", "unit"], [
        ("Hàng rào", "Ban ngày", "70", "dBA"),
        ("Nhà máy", "Ban đêm", "60", "dBA"),
        ("Khu dân cư", "Buổi tối", "55", "dBA"),
    ])
    tables = []
    for i, material in enumerate(("thép", "nhôm", "đồng")):
        table = schedule(f"sample_{i}", "Kiểm tra lô vật tư", ["item", "area", "qty", "unit"], [
            ("Mẫu kéo", "Bàn thử", "4", "mẫu"),
            ("Mẫu uốn", "Bàn thử", "5", "mẫu"),
            ("Mẫu mỏi", "Buồng kín", str(5 + i), "mẫu"),
        ], intro=[f"Phụ lục dùng cho lô {material}."])
        tables.append(table)
    edit(tables[2], 2, qty="9")
    training = schedule("training", "Đào tạo vận hành", ["item", "area", "unit", "qty", "term", "note"], [
        ("An toàn điện", "Xưởng A", "ca", "3", "Thứ ba", "Dùng bảng kiểm"),
        ("Cô lập nguồn", "Xưởng A", "ca", "2", "Thứ tư", "Khóa tủ điện"),
        ("Ứng cứu cháy", "Sân sau", "ca", "1", "Thứ năm", "Diễn tập"),
    ], noisy=True)
    edit(training, 2, qty="2", term="Thứ sáu")
    deposit = schedule("deposit", "Đối chiếu ký quỹ", ["item", "area", "amount", "currency", "pct", "unit", "note"], [
        ("Bảo lãnh", "Khu Bắc", "(1.000)", "USD", "12,5%", "lô", "Có hồ sơ"),
        ("Tạm giữ", "Khu Tây", "1.234.567,89", "VND", "10%", "lô", "Chờ xác nhận"),
        ("Bổ sung", "Khu Đông", "1,234,567.89", "USD", "5%", "lô", ""),
    ])
    edit(deposit, 0, amount="(1.500)")
    edit(deposit, 1, pct="11,5%")
    return [tables, [training, deposit, retired]], [tables[::-1], [training, introduced, deposit]]


WIDE_PAIRS = (
    ("hieu-chuan", calibration, False),
    ("giao-nhan", dispatch, False),
    ("du-tru-kho", warehouses, False),
    ("doi-soat", settlement, False),
    ("thiet-bi-do", instruments, True),
    ("lay-mau", sampling, True),
    ("ban-giao", transfers, True),
    ("nghiem-thu-vat-tu", acceptance, True),
)


def wide_document(sheets, side):
    sections = []
    for page, tables in enumerate(sheets, 1):
        body = ["<h1>PHỤ LỤC HỢP ĐỒNG</h1>"] if page == 1 else []
        for table in tables:
            state = table[side]
            panels = state.get("panels")
            caption = table["caption"] + (" (tiếp theo)" if panels and page > 1 else "")
            body.append(f"<h2>Điều {page}. {escape(caption)}</h2>")
            body.extend(f"<p>{escape(paragraph)}</p>" for paragraph in table.get("intro", ()))
            body.append(table_html(table, side, panels[page - 1] if panels else state["order"], 0))
        body.append(f'<div class="number">Trang {page} / {len(sheets)}</div>')
        sections.append(f'<section class="sheet">{"".join(body)}</section>')
    css = CSS + "\n.plain th { background: none; }\n"
    return ('<!doctype html><html lang="vi"><head><meta charset="utf-8"/>'
            f'<style>{css}</style></head><body>{"".join(sections)}</body></html>')


def emit_wide_pair(render, number, profile, renderer):
    slug, scenario, holdout = profile
    old, new = scenario()
    sheets = {"old": old, "new": new}
    positions = {side: list(dict.fromkeys(table["id"] for page in sheets[side] for table in page))
                 for side in SIDES}
    tables = {table["id"]: table for side in SIDES for page in sheets[side] for table in page}
    for table_id, table in tables.items():
        for side in SIDES:
            if table_id not in positions[side]:
                table[side] = {"columns": [], "rows": {}, "order": []}
    pair_id = f"{number:02d}-{slug}"
    truth = {"schema_version": 1, "pair": pair_id, "seed": SEED + number - 1, "holdout": holdout,
             "renderer": renderer, "tables": [oracle(table, positions) for table in tables.values()],
             "layout": {}}
    pair_dir = ROOT / "pairs" / pair_id
    pair_dir.mkdir(parents=True, exist_ok=True)
    for side in SIDES:
        truth["layout"][side] = render(wide_document(sheets[side], side), pair_dir / f"{side}.pdf")
        if any(panel["box"][3] >= 550 for panel in truth["layout"][side]):
            raise ValueError(f"{pair_id} {side} table crosses the page footer")
    truth_dir = ROOT / "ground_truth"
    truth_dir.mkdir(exist_ok=True)
    (truth_dir / f"{pair_id}.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(pair_id)


def generate(renderer, wide_only=False):
    def emit_all(render):
        if not wide_only:
            for index, profile in enumerate(PROFILES):
                emit_pair(render, index, profile, renderer)
        for number, profile in enumerate(WIDE_PAIRS, 9):
            emit_wide_pair(render, number, profile, renderer)

    if renderer == "cairo":
        from render_cairo import render

        emit_all(render)
        return

    # Keep browser profiles and Playwright's own temporary files inside blitz.
    with tempfile.TemporaryDirectory(prefix=".render-", dir=ROOT) as tmp:
        old_tmp = os.environ.get("TMPDIR")
        os.environ["TMPDIR"] = tmp
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                page = browser.new_page(viewport={"width": 1120, "height": 790})
                page.emulate_media(media="print")
                emit_all(lambda html, path: render_playwright(page, html, path))
                browser.close()
        finally:
            if old_tmp is None:
                os.environ.pop("TMPDIR", None)
            else:
                os.environ["TMPDIR"] = old_tmp


def emit_pair(render, index, profile, renderer):
    slug, _, _, _, holdout = profile
    pair_id = f"{index + 1:02d}-{slug}"
    tables = make_tables(profile, index, random.Random(SEED + index))
    positions = {"old": ["scope", "stage_a", "stage_b"], "new": ["scope", "stage_a", "stage_b"]}
    if index % 3 != 0:
        positions["new"][1:] = reversed(positions["new"][1:])
    pair_dir = ROOT / "pairs" / pair_id
    pair_dir.mkdir(parents=True, exist_ok=True)
    truth_dir = ROOT / "ground_truth"
    truth_dir.mkdir(exist_ok=True)
    oracle_doc = {"schema_version": 1, "pair": pair_id, "seed": SEED + index, "holdout": holdout,
                  "renderer": renderer, "tables": [oracle(table, positions) for table in tables], "layout": {}}
    for side in SIDES:
        html = document(profile, tables, positions, side, index)
        oracle_doc["layout"][side] = render(html, pair_dir / f"{side}.pdf")
        for panel in oracle_doc["layout"][side]:
            if panel["box"][3] >= 550:
                raise ValueError(f"{pair_id} {side} table crosses the page footer")
    truth_path = truth_dir / f"{pair_id}.json"
    truth_path.write_text(json.dumps(oracle_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(pair_id)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renderer", choices=("playwright", "cairo"), default="playwright")
    parser.add_argument("--wide-only", action="store_true", help="regenerate only pairs 09–16")
    args = parser.parse_args()
    generate(args.renderer, args.wide_only)
