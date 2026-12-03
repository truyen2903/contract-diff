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
                side: {"id": table_id, "index": positions[side].index(table_id)} for side in SIDES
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
    widths = "".join(f'<col style="width:{WIDTHS[c] / sum(WIDTHS[k] for k in cols):.8%}"/>' for c in cols)

    def header(column, extra=""):
        return f'<th data-col="{column}" {extra}>{HEADERS[column]}</th>'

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
            if table["noisy"] and ((side == "old" and (key, c) == ("r04", "item"))
                                   or (side == "new" and (key, c) in table["format_only"])):
                value = value.replace(" ", "<br/>", 1)
            cells.append(f'<td data-col="{c}"{attrs}>{value}</td>')
        records.append(f'<tr data-row="{key}">{"".join(cells)}</tr>')
    style = "ruled" if table["noisy"] and (index + (side == "new")) % 2 else ""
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


def generate(renderer):
    if renderer == "cairo":
        from render_cairo import render

        for index, profile in enumerate(PROFILES):
            emit_pair(render, index, profile, renderer)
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
                for index, profile in enumerate(PROFILES):
                    emit_pair(lambda html, path: render_playwright(page, html, path),
                              index, profile, renderer)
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
    generate(parser.parse_args().renderer)
