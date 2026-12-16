"""Dựng RESULTS.md từ kết quả đã đo, có bảng trang và bảng cặp PDF."""

import argparse
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
from statistics import mean
import unicodedata

from .corpus import DATA, LABELS, ROOT
from .run_bench import RESULTS, ranked


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def percent(value):
    return f"{100 * value:.2f}%"


def ratio(entry):
    return f"{entry['numerator']}/{entry['denominator']}"


def table(headers, rows):
    return ["| " + " | ".join(headers) + " |",
            "| " + " | ".join("---" for _ in headers) + " |",
            *("| " + " | ".join(map(str, row)) + " |" for row in rows), ""]


def page_table(results):
    rows = []
    for result in results:
        engine = result["engine"]["id"]
        score = result["summary"]
        accuracy = mean(score["critical"][label]["value"] for label in LABELS)
        rss = score["timing"]["peak_rss_kib"]
        blank = sum(page["status"] == "ok" and not page["text"].strip() for page in result["pages"])
        rows.append([engine, percent(accuracy), percent(score["cer"]["value"]),
                     *(ratio(score["critical"][label]) for label in LABELS), ratio(score["missing_lines"]),
                     f"{score['timing']['mean_s']:.2f}", f"{score['timing_300_dpi']['mean_s']:.2f}",
                     f"{rss / 1024:.1f}" if rss is not None else "—",
                     blank, f"{score['errors']}/{score['timeouts']}"])
    return table(("Cấu hình", "Khớp macro", "CER", "Tiền", "Ngày", "Tỷ lệ", "Phủ định", "Thiếu dòng",
                  "s/trang TB", "s/trang TB 300 DPI", "RSS MiB", "Trang rỗng", "Lỗi/timeout"), rows)


def fold(text):
    plain = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return "".join(char for char in plain if not unicodedata.combining(char))


def accent_example(result, truth):
    for page in result["pages"]:
        old = re.findall(r"[^\W\d_]+", truth[page["id"]], re.UNICODE)
        new = re.findall(r"[^\W\d_]+", page["text"], re.UNICODE)
        for op, a, b, c, d in SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
            if op != "replace" or b - a != d - c:
                continue
            for expected, got in zip(old[a:b], new[c:d], strict=True):
                if expected.casefold() != got.casefold() and fold(expected) == fold(got):
                    return page["id"], expected, got
    return None


def digit_errors(result):
    examples = []
    for page in result["pages"]:
        for error in page["critical_errors"]:
            if error["kind"] not in {"money", "date", "percent"} or not error["expected"]:
                continue
            expected, actual = error["expected"], error["page_text"]
            ref_digits, got_digits = (re.sub(r"\D", "", item) for item in (expected, actual))
            if (ref_digits and got_digits and ref_digits != got_digits
                    and SequenceMatcher(a=ref_digits, b=got_digits).ratio() >= .65):
                examples.append((page["id"], expected, actual))
    return examples


def analyses(results, data):
    truth = {page["id"]: page["text"] for page in read(data / "dev/truth.json")["pages"]}
    accents, digits = [], []
    for result in results:
        name = result["engine"]["id"]
        accent = accent_example(result, truth)
        if accent:
            page, expected, got = accent
            accents.append(f"`{name}` trên `{page}` đọc `{expected}` thành `{got.strip()}`")
        wrong = digit_errors(result)
        if wrong:
            page, expected, got = wrong[0]
            digits.append(f"`{name}` trên `{page}` đọc `{expected}` thành `{got.strip()}`")
    currency = []
    for result in results:
        name = result["engine"]["id"]
        match = next(((p["id"], e) for p in result["pages"] for e in p["critical_errors"]
                      if e["kind"] == "money" and e["expected"] and e["expected"].endswith("₫")
                      and e["page_text"] and re.sub(r"\D", "", e["expected"])
                      == re.sub(r"\D", "", e["page_text"])), None)
        if match and (not currency or (name.startswith(("paddle", "rapid")) and len(currency) < 3)):
            page, error = match
            currency.append(f"`{name}` trên `{page}` đọc `{error['expected']}` thành `{error['page_text']}`")
    return ["## Lỗi quan sát trên dev", "",
            "- Dấu tiếng Việt. " + (". ".join(accents[:6]) + "." if accents else "Các transcript chưa có ví dụ lệch dấu theo phép đối chiếu này."),
            "- Chữ số trong cụm. " + (". ".join(digits[:5]) + "." if digits else "Chưa thấy chuỗi chữ số khác đáp án trong các cụm còn đọc ra chữ số."),
            *(["- Sai ký hiệu tiền dù giữ nguyên chữ số. " + ". ".join(currency) + "."] if currency else []),
            "- Xem `critical_errors` trong JSON để phân biệt cụm bị bỏ sót, cụm nhận sai và cụm phát sinh. CER gộp theo số ký tự nên một sai sót nhỏ ở ký hiệu tiền tệ hoặc phủ định có thể đổi điểm khớp cả cụm.", ""]


def pair_table(pairs):
    rows = []
    for result in pairs:
        score = result["summary"]
        expected = [f"{v['found']}/{v['total']}" for v in score["expected_by_category"].values()]
        rows.append([result["engine"], f"{score['same_zero_diff']}/{score['same_pairs']}",
                     score["same_diff_rows"], *expected, score["dig_native_match"], score["dig_ocr_calls"]])
    return table(("Cấu hình", "Same sạch", "Cụm báo giả", "Chg đúng", "Hyb đúng", "Dig đúng",
                  "Dig trùng worker gốc", "Lượt OCR dig"), rows)


def inventory(results):
    rows = []
    for item in results:
        entry = item["engine"]
        versions = ", ".join(f"{k} {v}" for k, v in entry.get("versions", {}).items()) or entry.get("version", "—")
        models = ", ".join(f"`{m['file']}` ({m['bytes'] / 1024**2:.2f} MiB)" for m in entry["models"]) or "—"
        rows.append([entry["id"], versions, entry["license"], models, entry.get("reason", "Đã đo")])
    return table(("Cấu hình", "Phiên bản", "Giấy phép", "Trọng số trên đĩa", "Trạng thái"), rows)


def make_report(results, data):
    machine = read(results / "machine.json")
    dev = ranked(results / "dev")
    selection = results / "holdout/selection.json"
    selected = read(selection)["engines"] if selection.exists() else []
    holdout = [item for item in ranked(results / "holdout") if item["engine"]["id"] in selected]
    pairs = [read(path) for path in sorted((results / "pairs").glob("*.json"))]
    pair_lookup = {result["engine"]: result for result in pairs}
    lines = [
        "# Kết quả benchmark OCR hợp đồng tiếng Việt", "",
        f"Đo kỹ thuật trên dữ liệu tổng hợp bằng {machine['os']}, kernel {machine['kernel']}, "
        f"{machine['cpu']} với {machine['logical_cpus']} CPU logic và Python {machine['python']}. "
        "Mỗi lần chạy xử lý một trang trên CPU. Thời gian gồm mở process, nạp model và OCR. "
        "Giới hạn 120 giây/trang. RSS là giá trị lớn nhất trong các lần gọi, theo GNU Time.", "",
        "## Dev · 24 trang", "",
        "Xếp hạng bằng trung bình tỷ lệ khớp nguyên cụm của bốn nhãn, sau đó xét CER và thời gian 300 DPI. "
        "Trang hết thời gian hoặc lỗi vẫn đóng góp đầy đủ chữ và cụm tham chiếu vào mẫu số. "
        "Tiền, ngày, tỷ lệ và phủ định ghi số khớp trên số mục. Thiếu dòng ghi số bỏ sót trên số dòng.", "",
        *page_table(dev), *analyses(dev, data),
    ]
    psm6 = next((row for row in dev if row["engine"]["id"] == "tess-vie-psm6"), None)
    if psm6:
        dropped = [(page["id"], page["missing_lines"][0]) for page in psm6["pages"] if page["missing_lines"][0]]
        if dropped:
            examples = ", ".join(f"{count} dòng trên `{page}`" for page, count in dropped[:4])
            lines.extend([f"Tesseract PSM 6 bỏ sót {examples}. Hai trang `dev-01` và `dev-14` có bảng kẻ khung.", ""])
    above_target = [row for row in dev if row["summary"]["timing_300_dpi"]["mean_s"] > 6]
    if above_target:
        slow = ", ".join(f"`{row['engine']['id']}` ({row['summary']['timing_300_dpi']['mean_s']:.2f} s)"
                         for row in above_target)
        lines.extend(["Thời gian trung bình ở 300 DPI vượt mốc 6 giây/trang ở các cấu hình " + slow + ".", ""])
    if holdout:
        lines.extend(["## Holdout · 10 trang", "",
                      "Cấu hình đã chốt theo dev gồm " + ", ".join(f"`{name}`" for name in selected) + ". "
                      "Bộ này dùng mẫu câu, seed và tổ hợp nhiễu riêng.", "", *page_table(holdout)])
        blank = [(result["engine"]["id"], [page["id"] for page in result["pages"]
                   if page["status"] == "ok" and not page["text"].strip()]) for result in holdout]
        observations = [f"`{engine}` trả trang rỗng ở " + ", ".join(f"`{page}`" for page in pages)
                        for engine, pages in blank if pages]
        if observations:
            lines.extend([". ".join(observations) + ". Các lượt này có mã thoát thành công và "
                          "mất toàn bộ số dòng của trang. Hai trang `holdout-05` và `holdout-10` "
                          "kết hợp tương phản thấp, nghiêng −2,7°, blur, nhiễu và JPEG ở 300 DPI.", ""])
    if pairs:
        lines.extend(["## Luồng so sánh · 15 cặp, 30 tài liệu, 60 trang", "",
                      "Cột Same sạch đếm cặp có đủ trang OCR và 0 cụm diff. Cột báo giả cộng các cụm diff "
                      "trên bốn cặp same. Các cột Chg, Hyb và Dig đo số thay đổi đáp án được tìm đúng.", "",
                      *pair_table(pairs)])
        labels = (*LABELS, "text")
        lines.extend(table(("Cấu hình", "Tiền", "Ngày", "Tỷ lệ", "Phủ định", "Chữ"),
                           [[row["engine"], *(f"{count['found']}/{count['total']}"
                              for label in labels for count in (row["summary"]["expected_by_label"][label],))]
                            for row in pairs]))
    if dev and holdout and pairs:
        winner = holdout[0]
        name, score = winner["engine"]["id"], winner["summary"]
        literal = mean(score["critical"][label]["value"] for label in LABELS)
        lines.extend(["## Đề xuất và giới hạn", "",
                      f"Ưu tiên `{name}` cho tích hợp thử nghiệm. Trên holdout, cấu hình này đạt "
                      f"{percent(literal)} khớp nguyên cụm, CER {percent(score['cer']['value'])} và "
                      f"{score['timing_300_dpi']['mean_s']:.2f} giây/trang ở 300 DPI. "
                      f"`{dev[0]['engine']['id']}` dẫn đầu dev. Thứ hạng holdout phản ánh khả năng "
                      "đọc các tổ hợp suy giảm chưa gặp trên dev.", ""])
        leader = dev[0]["engine"]["id"]
        if name in pair_lookup and leader in pair_lookup and leader != name:
            more_false = (pair_lookup[name]["summary"]["same_diff_rows"]
                          > pair_lookup[leader]["summary"]["same_diff_rows"])
            if more_false:
                changed_same = next(case for case in pair_lookup[name]["cases"]
                                    if case["category"] == "same" and case["changes"])
                example = changed_same["changes"][0]
                lines.extend([f"Dùng `{leader}` làm đối chứng khi giảm báo giả. Cấu hình dẫn đầu holdout "
                              f"đọc sai dấu ở cặp `{changed_same['id']}`, ví dụ `{example['old_text']}` "
                              f"thành `{example['new_text']}`. Cần đo lại mức báo giả của lựa chọn này "
                              "trên hai lần quét cùng hợp đồng.", ""])
        lines.extend(["Cần kiểm chứng thêm trên bản scan thực được phép sử dụng, tài liệu nhiều bố cục, "
                      "bảng nhiều cột, lớp chữ ẩn lỗi, trang xoay và Windows CPU. "
                      "Đo riêng render, OCR, parser, đối sánh cấu trúc và thời gian cho cả hợp đồng nhiều trang.", ""])
    lines.extend(["## Engine, giấy phép và dung lượng model", ""])
    all_dev = [read(path) for path in sorted((results / "dev").glob("*.json"))]
    lines.extend(inventory(all_dev))
    lines.extend(["Giấy phép trong bảng dựa trên metadata gói. Model PP-OCRv5 ONNX của RapidOCR có "
                  "thông báo Apache-2.0 trong wheel. Với trọng số VietOCR và EasyOCR, giấy phép phân phối riêng "
                  "của từng tệp chưa được xác minh trong phép đo này. SHA-256 và byte chính xác nằm trong JSON.", "",
                  "Dữ liệu, phương pháp, điều kiện chạy lại và phạm vi đối sánh được ghi ở [README.md](README.md).", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=RESULTS)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--out", type=Path, default=ROOT / "RESULTS.md")
    args = parser.parse_args()
    args.out.write_text(make_report(args.results, args.data), encoding="utf-8")


if __name__ == "__main__":
    main()
