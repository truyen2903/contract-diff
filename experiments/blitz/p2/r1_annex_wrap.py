# Repro R1: wrapped line starting with "Phụ lục 2." (previous line ends with "tại") is parsed as annex heading
import sys
sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from app.core.jobs import compare_structured_texts
old = """Điều 5. Tiến độ thực hiện
1. Bên B phải hoàn thành toàn bộ công việc trước ngày 30/09/2026 theo tiến độ chi tiết tại Phụ lục 2.
2. Bên A thanh toán 30% giá hợp đồng trong vòng 15 ngày.
3. Phạt chậm tiến độ 0,1% mỗi ngày.
Điều 6. Bảo hành
1. Thời hạn bảo hành 24 tháng."""
new = """Điều 5. Tiến độ thực hiện
1. Bên B phải hoàn thành toàn bộ công việc trước ngày 30/09/2026 theo tiến độ chi tiết tại
Phụ lục 2.
2. Bên A thanh toán 20% giá hợp đồng trong vòng 15 ngày.
3. Phạt chậm tiến độ 0,1% mỗi ngày.
Điều 6. Bảo hành
1. Thời hạn bảo hành 24 tháng."""
r = compare_structured_texts(old, new)
for a in r["alignments"]:
    n = {x["node_id"]:x for x in r["new_document"]["nodes"]}.get(a["new_node_id"])
    o = {x["node_id"]:x for x in r["old_document"]["nodes"]}.get(a["old_node_id"])
    print(a["category"], a["review_priority"], a["change_types"], (o or {}).get("number_label"), repr(((o or {}).get("own_text") or "")[:40]), "|", (n or {}).get("node_type"), repr(((n or {}).get("own_text") or "")[:50]))
