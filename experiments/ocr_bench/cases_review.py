"""Bộ ca kiểm tra cho vòng sửa "Bản gốc" (OCR): chất lượng quét, thay đổi dễ đọc nhầm và trang quét hỏng.

Văn bản hợp đồng tiếng Việt TỰ VIẾT (tổng hợp), không có tài liệu thật. Cùng định dạng đáp án với
``pairs.py`` nên chạy được bằng ``run_app_pairs``:

    experiments/ocr_bench/.venvs/bench/bin/python -m experiments.ocr_bench.cases_review --root DIR
    .venv/bin/python -m experiments.ocr_bench.run_app_pairs --data DIR/review --out out.json

Các ca (mỗi tài liệu 2 trang):
- ``q-same``: cùng nội dung, bản cũ quét 300 DPI sạch, bản mới quét 150 DPI nghiêng, mờ, nhiễu, JPEG.
  Không có thay đổi: mọi phát hiện đều là báo thừa.
- ``q-chg``: như ``q-same`` nhưng bản mới có 5 thay đổi: 12.500.000 → 125.000.000 đồng, 1,5% → 15%,
  bỏ chữ "không", "thuê" → "thuế", 60 → 90 ngày.
- ``c-chg``: 5 thay đổi đó, cả hai bên quét 300 DPI sạch (tách lỗi phát hiện khỏi lỗi chất lượng quét).
- ``d-chg``: 5 thay đổi đó, cả hai bên là PDF chữ số (đối chứng không OCR).
- ``h-fail-new`` / ``h-fail-old``: PDF hỗn hợp, trang 1 chữ số, trang 2 của MỘT bên là ảnh quét không đọc
  được (OCR không ra dòng nào -> trang "failed"). Thay đổi trên trang 2 có ``expect: "uncompared"``: không
  thể phát hiện, ứng dụng phải báo "chưa so sánh được" (CONTRACT §3), không phải ADDED/DELETED.
  ``expected_uncompared`` ghi bên lỗi và trang.

Đáp án ``answer.json`` được commit; PDF/PNG bị gitignore như dữ liệu khác của ``ocr_bench``.
"""

import argparse
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import pymupdf

from .corpus import DATA, FONTS, Scan, render, write_json, write_scan_pdf
from .pairs import digital_bytes

SEED = 418_607
CLEAN = Scan(300)
DEGRADED = Scan(150, skew=2.2, blur=.9, noise=14, ink=58, paper=228, jpeg=24)
# Bản quét bạc màu hoàn toàn: mực trùng màu nền -> ảnh trắng đều, OCR không ra dòng nào (trang "failed").
# Đã thử chữ nhạt hơn nền 1-6 mức, có/không nhiễu: bộ tiền xử lý thích nghi vẫn "đọc" ra vài chục dòng rác
# (trang "low_confidence", không phải "failed"), nên ca này dùng trang trắng hẳn.
UNREADABLE = Scan(150, blur=3.0, ink=244, paper=244)

PAGES = (
    ("ĐIỀU 1. GIÁ THUÊ VÀ THANH TOÁN",
     "Giá thuê mặt bằng mỗi tháng là 12.500.000 đồng.",
     "Khoản tiền thuê đất do Bên A tự kê khai.",
     "Lãi chậm trả được tính ở mức 1,5% mỗi tháng.",
     "Hai bên đối chiếu công nợ vào cuối mỗi quý."),
    ("ĐIỀU 2. NGHĨA VỤ CÁC BÊN",
     "Bên B không được cho thuê lại mặt bằng.",
     "Bên A báo trước ít nhất 60 ngày khi chấm dứt.",
     "Biên bản bàn giao được lập thành hai bản.",
     "Tranh chấp được giải quyết tại tòa án nơi có mặt bằng."),
)
# (trang, nhãn, chữ cũ, chữ mới); chữ cũ/mới phải xuất hiện đúng một lần trên trang.
EDITS = (
    (1, "money", "12.500.000 đồng", "125.000.000 đồng"),
    (1, "accent", "tiền thuê đất", "tiền thuế đất"),
    (1, "percent", "1,5% mỗi", "15% mỗi"),
    (2, "negation", "không được cho", "được cho"),
    (2, "number", "60 ngày", "90 ngày"),
)


def _span(lines, literal):
    text = "\n".join(lines)
    hits = [m.span() for m in re.finditer(r"(?<!\w)" + re.escape(literal) + r"(?!\w)", text)]
    if len(hits) != 1:
        raise ValueError((literal, hits))
    return list(hits[0])


def _apply(pages, edits):
    out = [list(page) for page in pages]
    for page, _label, old, new in edits:
        lines = out[page - 1]
        hit = [i for i, line in enumerate(lines) if old in line]
        if len(hit) != 1:
            raise ValueError(old)
        lines[hit[0]] = lines[hit[0]].replace(old, new, 1)
    return out


def _document(path, pages, specs, seed):
    """``specs[i]`` is ``None`` for a digital text page, else the scan condition of page i."""
    info = []
    with pymupdf.open() as pdf, TemporaryDirectory() as directory:
        scan_path = Path(directory) / "scan.pdf"
        for i, (lines, spec) in enumerate(zip(pages, specs, strict=True)):
            font = FONTS[i % len(FONTS)]
            if spec is None:
                data = digital_bytes(lines, font)
            else:
                image, truth = render(lines, spec, font, seed + i)
                write_scan_pdf(scan_path, image, truth)
                data = scan_path.read_bytes()
                image.save(path.with_name(f"{path.stem}-p{i + 1}.png"), dpi=(spec.dpi, spec.dpi), optimize=True)
            with pymupdf.open(stream=data, filetype="pdf") as page_pdf:
                pdf.insert_pdf(page_pdf)
            info.append({"page": i + 1, "source": "digital" if spec is None else "scan",
                         "dpi": None if spec is None else spec.dpi,
                         "condition": None if spec is None else {k: getattr(spec, k) for k in spec.__dataclass_fields__},
                         "unreadable": spec is UNREADABLE, "text": "\n".join(lines)})
        pdf.save(path, garbage=4, deflate=True, no_new_id=True)
    return info


CASES = (
    # id, category, edits?, old page specs, new page specs
    ("q-same", "quality", False, (CLEAN, CLEAN), (DEGRADED, DEGRADED)),
    ("q-chg", "quality", True, (CLEAN, CLEAN), (DEGRADED, DEGRADED)),
    ("c-chg", "clean", True, (CLEAN, CLEAN), (CLEAN, CLEAN)),
    ("d-chg", "digital", True, (None, None), (None, None)),
    ("h-fail-new", "hybrid-failed", True, (None, None), (None, UNREADABLE)),
    ("h-fail-old", "hybrid-failed", True, (None, UNREADABLE), (None, None)),
)


def generate(root=DATA):
    folder = root / "review"
    folder.mkdir(parents=True, exist_ok=True)
    cases = []
    for index, (case_id, category, changed, old_specs, new_specs) in enumerate(CASES):
        edits = EDITS if changed else ()
        old_pages = [list(page) for page in PAGES]
        new_pages = _apply(old_pages, edits)
        failed = {side: [i + 1 for i, spec in enumerate(specs) if spec is UNREADABLE]
                  for side, specs in (("old", old_specs), ("new", new_specs))}
        entry = {"id": case_id, "category": category, "changes": []}
        for page, label, old, new in edits:
            unreadable = page in failed["old"] or page in failed["new"]
            entry["changes"].append({
                "page": page, "label": label, "old": old, "new": new,
                "old_span": _span(old_pages[page - 1], old), "new_span": _span(new_pages[page - 1], new),
                "expect": "uncompared" if unreadable else "detect",
            })
        entry["expected_uncompared"] = [{"failed_side": side, "pages": pages}
                                        for side, pages in failed.items() if pages]
        for side, pages, specs in (("old", old_pages, old_specs), ("new", new_pages, new_specs)):
            filename = f"{case_id}-{side}.pdf"
            entry[side] = {"file": filename,
                           "pages": _document(folder / filename, pages, specs, SEED + index * 8 + (side == "new") * 4)}
        cases.append(entry)
    write_json(folder / "answer.json", {
        "source": "Văn bản hợp đồng tiếng Việt tự viết (tổng hợp), trang chữ ReportLab và trang quét Pillow.",
        "limits": ("Hai trang mỗi tài liệu, một cột, phông máy. Span là offset ký tự trong trang đáp án. "
                   "Thay đổi expect=uncompared nằm trên trang quét không đọc được, không thể phát hiện."),
        "seed": SEED,
        "documents": len(cases) * 2, "pages": sum(len(case[side]["pages"]) for case in cases for side in ("old", "new")),
        "cases": cases,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=DATA, help="thư mục gốc; ghi vào ROOT/review/")
    generate(parser.parse_args().root)
