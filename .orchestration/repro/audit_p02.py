"""Reproduce each audit finding against the current engine. Run with cwd = AEDD worktree."""
import sys
import time

sys.path.insert(0, ".")
from app.core import jobs
from app.engines import entity_extractor


def run(old, new):
    try:
        return jobs.compare_structured_texts(old, new)
    except Exception as error:  # report, this is a probe
        return {"error": f"{type(error).__name__}: {error}"}


def show(tag, old, new):
    result = run(old, new)
    if "error" in result:
        print(f"[{tag}] {result['error'][:150]}")
        return
    rows = []
    for row in result["alignments"]:
        deltas = [(d["signal_type"], d["is_value_changed"],
                   (d["old_entity"] or {}).get("normalized_value"), (d["new_entity"] or {}).get("normalized_value"))
                  for d in row["entity_deltas"]]
        rows.append(f"    {row['node_type'][:4]} {row['old_node_id']}>{row['new_node_id']} {row['category']}"
                    f" {row['review_priority']} review={row['needs_review']} {row['alignment_stage'][:12]}"
                    f" s={row['similarity_score']:.3f} deltas={deltas}")
    print(f"[{tag}] warnings={result['warnings']}")
    print("\n".join(rows))


def entities(text):
    node = {"node_id": "n", "own_text": text, "node_type": "PARAGRAPH", "parent_id": None,
            "source_segments": [], "number_label": None}
    try:
        found = entity_extractor.extract_entities(node, None)
    except Exception as error:
        return f"{type(error).__name__}: {error}"
    return [(e["signal_type"], e["raw_text"], e.get("money_amount") or e.get("percentage_rate")
             or e.get("duration_value") or e.get("date_iso") or e.get("modality_group")
             or e.get("cross_ref_target"), e.get("money_spelled_raw"), e["is_ambiguous"]) for e in found]


show("F-01A usd", "Điều 1. Giá là 1,000.50 USD.", "Điều 1. Giá là 100050 USD.")
show("F-01B rate", "Điều 1. Lãi suất chậm trả là 0,025%/ngày.", "Điều 1. Lãi suất chậm trả là 25%/ngày.")
show("F-02 recover",
     "Điều 1. Thanh toán\n1. Bên mua thanh toán 100.000.000 đồng tiền mặt tại văn phòng Hà Nội.",
     "Điều 1. Thanh toán\n1. Bên mua thanh toán 150.000.000 đồng chuyển khoản qua ngân hàng Vietcombank.")
show("F-03B duration", "Điều 1. Thời hạn\n1. Giao hàng trong 30 ngày.", "Điều 1. Thời hạn\n1. Giao hàng trong 90 ngày.")
show("F-03C format-masks-edit", "Điều 1. Bên A giao hàng tại Hà Nội với giá 100.000 đồng.",
     "Điều 1. Bên B đơn phương chấm dứt với giá 100.000 VND.")
show("F-04 spelled", "Điều 1. Thanh toán 100.000.000 đồng (Một trăm triệu đồng chẵn).",
     "Điều 1. Thanh toán 100.000.000 đồng (Hai trăm triệu đồng chẵn).")
show("F-05 negation", "Điều 1. Bên A cam kết bảo hành sản phẩm.", "Điều 1. Bên A không cam kết bảo hành sản phẩm.")
show("F-06A month", "Điều 1. Hoàn thành vào tháng 12 năm 2026.", "Điều 1. Hoàn thành vào tháng 12 năm 2027.")
show("F-06C dotdate", "Điều 1. Hiệu lực từ 15.03.2026.", "Điều 1. Hiệu lực từ 15.09.2026.")
print("[F-07.1 đ]", entities("Theo điểm đ khoản 2 Điều 5."))
show("F-07.2 unresolved", "Điều 1. Áp dụng khoản nêu trên.", "Điều 1. Áp dụng điều này.")
show("F-08 sentence-leak", "Điều 1. Phạt 8% trên phần vi phạm. Bên A báo khi gửi văn bản.",
     "Điều 1. Phạt 8% trên phần vi phạm. Bên A báo khi gửi email.")
f19 = ("Điều 1. Nội dung\n1. Phần mở đầu sẽ bị xóa hoàn toàn khỏi hợp đồng.\n"
       "2. Bên A bảo mật toàn bộ thông tin kỹ thuật của dự án.\n3. Bên A bảo mật toàn bộ thông tin kỹ thuật của dự án.",
       "Điều 1. Nội dung\n1. Bên A bảo mật toàn bộ thông tin tài chính của dự án.\n"
       "2. Bên A bảo mật toàn bộ thông tin tài chính của dự án.\n3. Phần kết thúc được bổ sung mới hoàn toàn vào hợp đồng.")
show("F-19 crossed", *f19)
long = "Bên mua thanh toán theo hợp đồng. "
show("F-22 inline-title", "Điều 1. " + long * 70, "Điều 1. " + long * 69 + "Bên mua thanh toán theo phụ lục.")

for size in (2000, 4000, 8000):
    started = time.perf_counter()
    run("1" * size, "1" * size)
    print(f"[F-14 redos] {size} digits: {time.perf_counter() - started:.2f}s")
