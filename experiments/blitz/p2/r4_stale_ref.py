# Repro R4: reference text unchanged but its target article was renumbered/moved -> is the referencing clause flagged?
import sys
sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from app.core.jobs import compare_structured_texts
def rows(old,new):
    r=compare_structured_texts(old,new); on={n["node_id"]:n for n in r["old_document"]["nodes"]}
    for a in r["alignments"]:
        o=on.get(a["old_node_id"])
        print("  ",a["category"],a["review_priority"],a["review_reasons"],(o or {}).get("number_label"),repr(((o or {}).get("own_text") or "")[:50]))
base_old="""Điều 1. Giá
1. Giá hợp đồng chỉ được điều chỉnh theo quy định tại Điều 2 của hợp đồng này.
2. Phạt vi phạm áp dụng theo khoản 1 Điều 3.
3. Chi tiết xem Phụ lục 1.
Điều 2. Điều chỉnh giá
1. Giá được điều chỉnh khi chỉ số tăng quá 8%.
Điều 3. Phạt
1. Mức phạt 0,1% mỗi ngày.
Phụ lục 1. Bảng giá
Đơn giá 100.000 đồng."""
new_ins=base_old.replace("Điều 2. Điều chỉnh giá","Điều 2. Bảo lãnh\n1. Bảo lãnh 5% giá hợp đồng.\nĐiều 3. Điều chỉnh giá").replace("Điều 3. Phạt","Điều 4. Phạt")
print("A) insert new Điều 2; ref texts unchanged (stale refs):"); rows(base_old,new_ins)
new_mv=base_old.replace("Điều 3. Phạt\n1. Mức phạt 0,1% mỗi ngày.\n","").replace("Điều 2. Điều chỉnh giá","Điều 2. Phạt\n1. Mức phạt 0,1% mỗi ngày.\nĐiều 3. Điều chỉnh giá")
print("B) swap Điều 2 <-> Điều 3 order; ref texts unchanged:"); rows(base_old,new_mv)
