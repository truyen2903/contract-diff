# Repro R2: same text, different line wrapping -> structure differs when a wrapped line starts with "Điều N." / "Phần N" / "Chương N" / "Khoản" etc.
import sys
sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from app.core.jobs import compare_structured_texts
def go(label, mid_old, mid_new):
    old = f"Điều 5. Tiến độ\n1. Bên B hoàn thành công việc {mid_old}.\n2. Bên A thanh toán 30% giá hợp đồng.\n3. Phạt chậm 0,1% mỗi ngày.\nĐiều 6. Bảo hành\n1. Bảo hành 24 tháng."
    new = f"Điều 5. Tiến độ\n1. Bên B hoàn thành công việc {mid_new}.\n2. Bên A thanh toán 30% giá hợp đồng.\n3. Phạt chậm 0,1% mỗi ngày.\nĐiều 6. Bảo hành\n1. Bảo hành 24 tháng."
    r = compare_structured_texts(old, new)
    cats = {}
    for a in r["alignments"]: cats[(a["category"], a["review_priority"])] = cats.get((a["category"], a["review_priority"]), 0) + 1
    print(f"{label:28s}", dict(cats))
go("identical (control)", "theo Phụ lục 2", "theo Phụ lục 2")
go("Phụ lục 2. after 'tại'", "tại Phụ lục 2", "tại\nPhụ lục 2")
go("Phụ lục 2 after 'theo'", "theo Phụ lục 2", "theo\nPhụ lục 2")
go("Phụ lục 2 after 'trong'", "như trong Phụ lục 2", "như trong\nPhụ lục 2")
go("Chương II after 'tại'", "tại Chương II", "tại\nChương II")
go("Phần 2 after 'xem'", "xem Phần 2", "xem\nPhần 2")
go("Điều 7. after 'xem'", "xem Điều 7", "xem\nĐiều 7")
go("Điều 7 after 'tại các'", "tại các Điều 7", "tại các\nĐiều 7")
go("Điều 7 after 'phù hợp'", "phù hợp Điều 7", "phù hợp\nĐiều 7")
go("Điều 7 after 'trừ'", "trừ Điều 7", "trừ\nĐiều 7")
