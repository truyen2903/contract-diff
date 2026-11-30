"""Rebuild inputs from explicitly selected local PDFs, independently of ContractDiff.

Optional rebuild dependency: PyMuPDF. Review/finalization need only Python's stdlib.
"""
import argparse
import copy
import difflib
import json
from pathlib import Path

import pymupdf

from pilot_lib import LABELS, clean_page, make_changes, proposal, sha256, write_json

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [
    ("S01", "2011_445 + 446-09_2011_TT-BXD.pdf"),
    ("S02", "09_2016_TT-BXD(13923).pdf"),
    ("S03", "08_2016_TT-BXD(13916).pdf"),
    ("S04", "2023_615 + 616_02-2023-TT-BXD.pdf"),
    ("S05", "2017_725 + 726_16-2017-TT-BCT.pdf"),
    ("S06", "2020_817 + 818_18-2020-TT-BCT.pdf"),
]
NATURAL = [
    ("N01", "Thi công xây dựng · 2011 → 2016", "B-CONSTRUCTION", ("S01", 6, 36), ("S02", 22, 56)),
    ("N02", "Tư vấn xây dựng · 2016 → 2023", "B-CONSTRUCTION", ("S03", 17, 36), ("S04", 19, 42)),
    ("N03", "Điện mặt trời nối lưới · 2017 → 2020", "A-PPA", ("S05", 18, 34), ("S06", 12, 31)),
]


def extract(source, first, last):
    doc = pymupdf.open(ROOT / "sources" / (source + ".pdf"))
    units, removed, raw = [], [], []
    for number in range(first, last + 1):
        text = doc[number - 1].get_text(sort=True)
        raw.append({"physical_page": number, "text": text})
        page_units, page_removed = clean_page(text, number)
        units.extend(page_units)
        removed.extend(page_removed)
    start = next(i for i, u in enumerate(units) if u["text"].startswith("Điều 1."))
    prefix = units[:start]
    units = units[start:]
    return units, {"source_id": source, "physical_page_range": [first, last], "raw_pages": raw,
                   "removed_running_headers": removed, "excluded_scope_prefix": prefix,
                   "canonical_units": units}


def persist_pair(pair, old, new, evidence):
    folder = ROOT / "pairs" / pair["pair_id"]
    folder.mkdir(parents=True, exist_ok=True)
    for side, value in (("old", old), ("new", new)):
        pair[side + "_text"] = value
        (folder / (side + ".txt")).write_text(value + "\n", encoding="utf-8", newline="\n")
        pair[side + "_file"] = f"pairs/{pair['pair_id']}/{side}.txt"
    write_json(folder / "evidence.json", evidence)
    pair["evidence_file"] = f"pairs/{pair['pair_id']}/evidence.json"
    write_json(folder / "proposed_labels.json", pair["changes"])


def table_text(rows, markdown=False):
    header = ["STT", "Tên công việc", "Đơn vị", "KL theo HĐ", "KL thực hiện", "Đơn giá (đồng)",
              "Thành tiền HĐ (đồng)", "Thành tiền thực hiện (đồng)", "Ghi chú"]
    data = [header] + [r["cells"] for r in rows]
    if markdown:
        return "\n".join("| " + " | ".join(row) + " |" for row in data[:1]) + "\n|" + "---|" * 9 + "\n" + "\n".join("| " + " | ".join(row) + " |" for row in data[1:])
    return "\n".join("\t".join(row) for row in data)


def make_tables():
    values = [
        ["1", "Bê tông nền", "m³", "40", "36", "1.200.000", "48.000.000", "43.200.000", "Nghiệm thu đợt 1"],
        ["2", "Cốt thép", "kg", "2.000", "1.800", "18.000", "36.000.000", "32.400.000", "Nghiệm thu đợt 1"],
        ["3", "Ván khuôn", "m²", "120", "100", "150.000", "18.000.000", "15.000.000", "Tạm giữ 5%"],
        ["4", "Nhân công", "công", "30", "25", "350.000", "10.500.000", "8.750.000", "Chờ nghiệm thu"],
        ["5", "Vận chuyển", "chuyến", "10", "8", "800.000", "8.000.000", "6.400.000", "Hạn 30/11/2026"],
    ]
    old = [{"row_id": f"R{i + 1}", "cells": row} for i, row in enumerate(values)]
    new = copy.deepcopy(old)
    new[0]["cells"][5:8] = ["1.250.000", "50.000.000", "45.000.000"]
    new[1]["cells"][4], new[1]["cells"][7] = "1.900", "34.200.000"
    new[2]["cells"][8] = "Tạm giữ 7%"
    new[4]["cells"][8] = "Hạn 15/12/2026"
    new = [new[2], new[0], new[1], new[4], {"row_id": "R6", "cells":
           ["6", "Máy đào", "ca", "8", "6", "1.500.000", "12.000.000", "9.000.000", "Hạng mục bổ sung"]}]
    changes = []

    def add(left, right, labels, description, meaning=True, coordinate=None):
        event = {"labels": labels, "meaning_changed": meaning, "description": description,
                 "old_quote": left, "new_quote": right}
        changes.append({"change_id": f"T01-C{len(changes) + 1:03d}", "opcode": "controlled",
                        "old_text": left, "new_text": right, "old_pages": [58], "new_pages": [],
                        "proposal": event, "table_coordinate": coordinate})

    for rid, col, label in [("R1", 5, "MONEY_CHANGE"), ("R1", 6, "MONEY_CHANGE"), ("R1", 7, "MONEY_CHANGE"),
                            ("R2", 4, "MODIFIED"), ("R2", 7, "MONEY_CHANGE"),
                            ("R3", 8, "PERCENTAGE_CHANGE"), ("R5", 8, "DATE_DURATION_CHANGE")]:
        left = next(r for r in old if r["row_id"] == rid)["cells"][col]
        right = next(r for r in new if r["row_id"] == rid)["cells"][col]
        add(left, right, ["TABLE_CELL", label], f"Sửa ô {rid}, cột {col + 1}: {left} → {right}.", coordinate=[rid, col])
    add("\t".join(old[3]["cells"]), "", ["TABLE_ROW_DELETED"], "Xóa hàng R4 (Nhân công).")
    add("", "\t".join(new[-1]["cells"]), ["TABLE_ROW_ADDED"], "Thêm hàng R6 (Máy đào).")
    add("\t".join(old[2]["cells"]), "\t".join(new[0]["cells"]), ["TABLE_ROW_MOVED"],
        "Chuyển R3 từ vị trí thứ 3 lên đầu. Thay đổi % của R3 được duyệt riêng ở sự kiện sửa ô.", False)
    return old, new, changes


def main(source_root):
    if (ROOT / "dataset.json").exists():
        raise SystemExit("Bộ pilot đã tồn tại. Không ghi đè bản đã khóa hoặc tiến độ duyệt.")
    (ROOT / "sources").mkdir(parents=True, exist_ok=True)
    sources = []
    for sid, filename in SOURCES:
        raw = (source_root / filename).read_bytes()
        (ROOT / "sources" / (sid + ".pdf")).write_bytes(raw)
        sources.append({"source_id": sid, "original_filename": filename, "file": f"sources/{sid}.pdf",
                        "sha256": sha256(raw), "origin": "User-provided local Công báo PDF",
                        "canonical_url": None, "retrieval_date": None, "reuse_permission": "PENDING_AUTHOR_REVIEW"})
    pairs = []
    for pid, title, family, left, right in NATURAL:
        old_units, old_evidence = extract(*left)
        new_units, new_evidence = extract(*right)
        changes = make_changes(pid, old_units, new_units)
        pair = {"pair_id": pid, "title": title, "kind": "NATURAL_TEMPLATE_REVISION",
                "root_cluster": family, "split": "pilot_review", "old_source": left[0], "new_source": right[0],
                "old_page_range": list(left[1:]), "new_page_range": list(right[1:]), "changes": changes,
                "scope": "Từ Điều 1 đến cuối phần thân hợp đồng trong phạm vi trang; không gồm phụ lục bảng.",
                "unchanged_unit_count": sum(b - a for op, a, b, c, d in difflib.SequenceMatcher(
                    None, [u['text'] for u in old_units], [u['text'] for u in new_units], autojunk=False).get_opcodes() if op == 'equal')}
        persist_pair(pair, "\n".join(u["text"] for u in old_units), "\n".join(u["text"] for u in new_units),
                     {"old": old_evidence, "new": new_evidence})
        pairs.append(pair)
        print(pid, len(changes), "vùng khác biệt", flush=True)
    old, new, changes = make_tables()
    doc = pymupdf.open(ROOT / "sources/S02.pdf")
    page = doc[57]
    header_evidence = [t.extract()[:2] for t in page.find_tables().tables]
    page.get_pixmap(matrix=pymupdf.Matrix(1.25, 1.25), alpha=False).save(str(ROOT / "sources/table-template-page58.png"))
    for pid, title, rows, markdown, events in [
        ("T01", "Bảng khối lượng / đơn giá · sửa ô, thêm/xóa/di chuyển hàng", new, False, changes),
        ("T02", "Bảng · chỉ đổi cách trình bày TSV → Markdown", old, True, None),
        ("T03", "Bảng · không thay đổi (ca âm)", old, False, None),
    ]:
        left, right = table_text(old), table_text(rows, markdown)
        if events is None:
            event = proposal(left, right, "equal" if pid == "T03" else "replace")
            event.update(labels=["UNCHANGED" if pid == "T03" else "FORMAT_ONLY"], meaning_changed=False,
                         description="Không ô dữ liệu nào thay đổi; kiểm tra báo động giả.")
            events = [{"change_id": pid + "-C001", "opcode": "negative_control", "old_text": left,
                       "new_text": right, "old_pages": [58], "new_pages": [], "proposal": event}]
        pair = {"pair_id": pid, "title": title, "kind": "CONTROLLED_TABLE_ON_REAL_TEMPLATE",
                "root_cluster": "B-CONSTRUCTION", "split": "pilot_review", "old_source": "S02", "new_source": None,
                "old_table": old, "new_table": rows, "changes": events, "scope":
                "Khung bảng dựa trên trang 58 của S02; TẤT CẢ tên công việc và số liệu là giả định. STT giữ nguyên khi chuyển hàng."}
        persist_pair(pair, left, right, {"source_id": "S02", "physical_page": 58,
                     "source_table_headers": header_evidence, "all_cell_values": "SYNTHETIC",
                     "old_rows": old, "new_rows": rows, "rendered_header_matches_source": False,
                     "note": "Tên cột được viết gọn, tiêu đề hai tầng được trải phẳng; đây là thử nghiệm nội dung bảng, không phải PDF layout benchmark."})
        pairs.append(pair)
    artifacts = {}
    for path in sorted((ROOT / "sources").rglob("*")) + sorted((ROOT / "pairs").rglob("*")):
        if path.is_file():
            artifacts[path.relative_to(ROOT).as_posix()] = sha256(path.read_bytes())
    dataset = {"dataset_id": "contractdiff-pilot-v1", "created_date": "2026-11-29", "version": 1,
               "label_status": "MACHINE_PROPOSED_PENDING_HUMAN_REVIEW", "contractdiff_executed": False,
               "scientific_eligible": False, "labels": LABELS, "sources": sources, "pairs": pairs,
               "artifacts": artifacts, "limitations": ["Hai cụm bảo thủ A-PPA và B-CONSTRUCTION; không phải sáu họ độc lập.",
               "Nhãn gợi ý từ diff độc lập, không phải kết quả ContractDiff hoặc gold cấu trúc RQ1/RQ2.",
               "Không phải holdout. Không chạy scorer trước khi duyệt. Quyền tái phân phối chưa được xác minh."]}
    write_json(ROOT / "dataset.json", dataset)
    digest = sha256((ROOT / "dataset.json").read_bytes())
    write_json(ROOT / "manifest.json", {"dataset_id": dataset["dataset_id"], "dataset_sha256": digest,
               "pair_count": len(pairs), "review_item_count": sum(len(p["changes"]) for p in pairs),
               "source_pdf_count": len(sources), "contractdiff_executed": False, "scientific_eligible": False})
    from render_review import render
    render(ROOT)
    print("dataset_sha256", digest, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path, required=True)
    main(parser.parse_args().source_root)
