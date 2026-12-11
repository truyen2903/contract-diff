import sys, copy, random
sys.path.insert(0, '/tmp/claude-1000/s/042016737737/scratchpad/p2')
import gen, content as C
from content import base, sub, settext, idx, labels
from pairs import T, E
S1 = ["Bên B phải lập báo cáo kiểm tra chất lượng vật liệu đầu vào {}", "Bên A có trách nhiệm cung cấp mặt bằng thi công hạng mục {}",
      "Mỗi bên được quyền yêu cầu đối chiếu sổ sách thanh toán đợt {}", "Việc nghiệm thu khối lượng hoàn thành của gói {}", "Tiền bảo lãnh của gói thầu {}", "Hồ sơ hoàn công của công trình thuộc nhóm {}"]
S2 = ["Báo cáo phải kèm theo kết quả thí nghiệm do phòng thí nghiệm độc lập cấp.", "Mặt bằng phải được bàn giao kèm biên bản hiện trạng có xác nhận của tư vấn giám sát.",
      "Việc đối chiếu được thực hiện tại trụ sở của bên được yêu cầu vào giờ hành chính.", "Biên bản nghiệm thu phải có chữ ký của chủ đầu tư và nhà thầu thi công.",
      "Bảo lãnh phải do ngân hàng có vốn điều lệ trên mười nghìn tỷ đồng phát hành.", "Hồ sơ gồm bản vẽ, nhật ký thi công và các chứng chỉ vật liệu đã sử dụng."]
def mk(i):
    return (S1[i].format(chr(65+i)) + " trong vòng %02d ngày làm việc." % (5+i), S2[i])
def q1():
    o = base(16, 2); t = T()
    # insert 6 two-sentence clauses into articles scope/dutyA/dutyB/accept/warranty/dispute (after clause 1)
    targets = ["scope1", "dA1", "dB1", "acc1", "war1", "dis1"]
    for i, tg in enumerate(targets):
        a, b = mk(i); j = idx(o, tg); o.insert(j + 1, ("kh", a + " " + b, f"s{i}"))
    n = copy.deepcopy(o)
    # splits: s0,s1,s2 ; merges (in old two adjacent clauses -> in new one): construct m0,m1,m2 as extra old pairs
    for i in range(3):
        a, b = mk(i); j = idx(n, f"s{i}"); n[j] = ("kh", a, f"s{i}"); n.insert(j + 1, ("kh", b, f"s{i}b"))
        E(t, kind="SPLIT", node=f"s{i}", parts=[f"s{i}", f"s{i}b"])
    for i in (3, 4, 5):
        a, b = mk(i); j = idx(o, f"s{i}"); o[j] = ("kh", a, f"s{i}"); o.insert(j + 1, ("kh", b, f"s{i}b"))
        j = idx(n, f"s{i}"); n[j] = ("kh", a + " " + b, f"s{i}")
        E(t, kind="MERGE", nodes=[f"s{i}", f"s{i}b"])
    return o, n, t
def q2():  # moves with edits + article-level moves with edits
    o = base(17, 2); n = copy.deepcopy(o); t = T()
    def mv(B, id_, after):
        i = idx(B, id_); blk = B.pop(i); j = idx(B, after); B.insert(j + 1, blk)
    mv(n, "dB3", "dA3"); sub(n, "dB3", "an toàn lao động", "an toàn lao động và phòng chống cháy nổ"); E(t, kind="MOVE+EDIT", node="dB3")
    mv(n, "acc2", "pay3"); sub(n, "acc2", "5 ngày làm việc", "10 ngày làm việc"); E(t, kind="MOVE+EDIT_DURATION", node="acc2")
    mv(n, "ter2", "pen2"); sub(n, "ter2", "20 ngày", "40 ngày"); E(t, kind="MOVE+EDIT_DURATION", node="ter2")
    mv(n, "fin1", "dis1"); sub(n, "fin1", "04 bản", "02 bản"); E(t, kind="MOVE+EDIT_NUMBER", node="fin1")
    mv(n, "pen1", "price1"); sub(n, "pen1", "0,1%", "0,3%"); E(t, kind="MOVE+EDIT_PERCENT", node="pen1")
    # article move+edit: warranty article moved before payment with edit
    s = idx(n, "warranty"); e = idx(n, "terminate"); blk = n[s:e]; del n[s:e]; j = idx(n, "pay"); n[j:j] = blk
    sub(n, "war1", "24 tháng", "36 tháng"); E(t, kind="ARTICLE_MOVE+EDIT_DURATION", node="war1")
    return o, n, t
def q3():  # sub-point clauses (a,b,c) within a clause, edits within points; point added/deleted
    o = base(18, 2)
    i = idx(o, "acc1")
    for k, tx in enumerate(["Biên bản nghiệm thu khối lượng hoàn thành có giá trị 100.000.000 đồng.", "Biên bản kiểm tra chất lượng vật liệu đầu vào.", "Nhật ký thi công có xác nhận của tư vấn giám sát.", "Chứng chỉ xuất xưởng của thiết bị chính."]):
        o.insert(i + 1 + k, ("pt", tx, f"pt{k}"))
    n = copy.deepcopy(o); t = T()
    sub(n, "pt0", "100.000.000 đồng", "10.000.000 đồng"); E(t, kind="MONEY", node="pt0")
    del n[idx(n, "pt1")]; E(t, kind="POINT_DELETED", node="pt1")
    j = idx(n, "pt3"); n.insert(j + 1, ("pt", "Bảo lãnh bảo hành có giá trị 5% giá hợp đồng.", "pt4")); E(t, kind="POINT_ADDED_PERCENT", node="pt4")
    sub(n, "pt2", "có xác nhận", "không có xác nhận"); E(t, kind="NEG", node="pt2")
    return o, n, t
PAIRS = {"16-split-merge-bulk": q1, "17-move-edit": q2, "18-points": q3}
if __name__ == "__main__":
    for name, f in PAIRS.items():
        o, n, t = f(); t["labels_old"] = labels(o); t["labels_new"] = labels(n)
        print(name, gen.write_pair(name, o, n, t))

def q4():  # mixed prose paragraphs + tables, unnumbered paragraphs moved/edited/deleted
    o = base(19, 2); t = T()
    o.insert(0, ("p", "Căn cứ Bộ luật Dân sự số 91/2015/QH13 ngày 24/11/2015; Căn cứ Luật Thương mại số 36/2005/QH11; Căn cứ nhu cầu và khả năng của hai bên.", "rec"))
    o.insert(1, ("p", "BÊN A: Công ty Cổ phần Cấp thoát nước Đô thị, mã số thuế 0101234567, điện thoại 0243 123 4567, đại diện ông Nguyễn Văn An, chức vụ Tổng giám đốc.", "partyA"))
    o.insert(2, ("p", "BÊN B: Công ty TNHH Thiết bị Công nghiệp Việt, mã số thuế 0109876543, điện thoại 0243 765 4321, đại diện bà Trần Thị Bình, chức vụ Giám đốc.", "partyB"))
    def after(B, key, blk): B.insert(idx(B, key) + 1, blk)
    after(o, "scope4", ("p", "Ghi chú: các thiết bị nêu trên được giao theo tiêu chuẩn xuất xưởng; mọi sai lệch trên 5% so với tiêu chuẩn phải được ghi nhận bằng biên bản.", "note1"))
    after(o, "pay4", ("table", "Bảng 3. Tiến độ giải ngân", [["Giai đoạn","Tỷ lệ","Số tiền (đồng)"],["Tạm ứng","30%","750.000.000"],["Thiết bị","40%","1.000.000.000"],["Hoàn công","30%","750.000.000"]], "tg"))
    after(o, "tg", ("p", "Lưu ý: số tiền giải ngân nêu trên chưa bao gồm thuế giá trị gia tăng; Bên B xuất hóa đơn hợp lệ trước mỗi đợt thanh toán.", "note2"))
    after(o, "dA4", ("table", "Bảng 4. Nhân sự chủ chốt", [["Chức danh","Họ tên","Số lượng"],["Chỉ huy trưởng","Lê Văn Cường","01"],["Kỹ sư điện","Phạm Văn Đức","03"]], "ns"))
    after(o, "war4", ("p", "Điều khoản về bảo hành không áp dụng đối với phần hư hỏng do thiên tai, hỏa hoạn hoặc sử dụng sai quy trình vận hành.", "note3"))
    after(o, "ter3", ("table", "Bảng 5. Mức phạt chấm dứt sớm", [["Thời điểm","Mức phạt"],["Trước 30 ngày","5%"],["Sau 30 ngày","10%"]], "ph"))
    n = copy.deepcopy(o)
    settext(n, "partyA", lambda x: x.replace("0101234567", "0101234576")); E(t, kind="UNEXPLAINED_ID", node="partyA", note="tax id digit swap")
    settext(n, "partyB", lambda x: x.replace("0243 765 4321", "0243 765 4312")); E(t, kind="PHONE", node="partyB")
    sub(n, "note1", "5%", "15%"); E(t, kind="PERCENT_IN_PROSE", node="note1", prio="CRITICAL")
    # move note3 paragraph to after dutyB article last clause
    i = idx(n, "note3"); blk = n.pop(i); n.insert(idx(n, "dB4") + 1, blk); E(t, kind="PARA_MOVE", node="note3")
    sub(n, "note2", "chưa bao gồm", "đã bao gồm"); E(t, kind="NEG_IN_PROSE", node="note2")
    del n[idx(n, "rec")]; E(t, kind="PARA_DELETED", node="rec")
    i = idx(n, "tg"); b = list(n[i]); rows = [r[:] for r in b[2]]; rows[1][1] = "20%"; rows[1][2] = "500.000.000"; rows[2][1] = "50%"; rows[2][2] = "1.250.000.000"; b[2] = rows; n[i] = tuple(b)
    E(t, kind="TABLE", node="tg", note="2 rows percent+money")
    i = idx(n, "ns"); b = list(n[i]); rows = [r[:] for r in b[2]]; rows[2][2] = "05"; b[2] = rows; n[i] = tuple(b); E(t, kind="TABLE", node="ns", note="03->05")
    i = idx(n, "ph"); b = list(n[i]); rows = [r[:] for r in b[2]]; rows[2][1] = "20%"; b[2] = rows; n[i] = tuple(b); E(t, kind="TABLE", node="ph", note="10%->20%")
    return o, n, t
PAIRS["19-mixed-prose-tables"] = q4
if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "19":
    o, n, t = q4(); t["labels_old"] = labels(o); t["labels_new"] = labels(n)
    print(gen.write_pair("19-mixed-prose-tables", o, n, t))
