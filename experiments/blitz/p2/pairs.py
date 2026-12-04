import sys, copy, json
sys.path.insert(0, '/tmp/claude-1000/s/042016737737/scratchpad/p2')
import gen, content as C
from content import base, sub, settext, idx, labels

def T(): return {"edits": []}
def E(t, **kw): t["edits"].append(kw)

def p01():  # moved clauses across chapters (verbatim) + cross-chapter article move
    o = base(1, 3); n = copy.deepcopy(o); t = T()
    def mv(B, id_, after):
        i = idx(B, id_); blk = B.pop(i); j = idx(B, after); B.insert(j + 1, blk)
    lo, ln = None, None
    for id_, after in [("war3", "dB3"), ("dis3", "pen3"), ("price3", "scope4"), ("acc3", "dis1"), ("conf3", "def3")]:
        mv(n, id_, after)
        E(t, kind="MOVE_VERBATIM", node=id_, from_=labels(o)[id_], to_after=after)
    return o, n, t

def p02():  # split two, merge two
    o = base(2, 3); n = copy.deepcopy(o); t = T()
    # split dB1 into two clauses
    i = idx(n, "dB1"); txt = n[i][1]
    n[i] = ("kh", "Bên B phải bố trí đủ nhân lực để hoàn thành công việc đúng tiến độ.", "dB1")
    n.insert(i + 1, ("kh", "Bên B phải bố trí đủ thiết bị thi công để hoàn thành công việc đúng tiến độ.", "dB1b"))
    o_dB1 = o[idx(o, "dB1")]
    E(t, kind="SPLIT", node="dB1", parts=["dB1", "dB1b"])
    # split acc2 (two sentences)
    i = idx(o, "acc2")
    o[i] = ("kh", "Bên A phải ký biên bản nghiệm thu trong vòng 5 ngày làm việc kể từ ngày nhận được đề nghị nghiệm thu. Trường hợp Bên A không ký thì biên bản nghiệm thu được coi là đã chấp thuận sau 10 ngày làm việc.", "acc2")
    i = idx(n, "acc2")
    n[i] = ("kh", "Bên A phải ký biên bản nghiệm thu trong vòng 5 ngày làm việc kể từ ngày nhận được đề nghị nghiệm thu.", "acc2")
    n.insert(i + 1, ("kh", "Trường hợp Bên A không ký thì biên bản nghiệm thu được coi là đã chấp thuận sau 10 ngày làm việc.", "acc2b"))
    E(t, kind="SPLIT", node="acc2", parts=["acc2", "acc2b"])
    # merge ter1+ter2 -> one clause (old two, new one)
    i = idx(n, "ter1"); j = idx(n, "ter2")
    n[i] = ("kh", n[i][1] + " Khi chấm dứt hợp đồng, các bên phải thanh toán xong mọi nghĩa vụ tài chính trong vòng 20 ngày.", "ter1")
    n.pop(j)
    E(t, kind="MERGE", nodes=["ter1", "ter2"])
    # merge dis1+dis2
    i = idx(n, "dis1"); j = idx(n, "dis2")
    n[i] = ("kh", n[i][1] + " " + n[j][1], "dis1"); n.pop(j)
    E(t, kind="MERGE", nodes=["dis1", "dis2"])
    return o, n, t

def p03():  # insert Điều 5 -> renumber cascade; refs update
    o = base(3, 3); n = copy.deepcopy(o); t = T()
    i = idx(n, "progress")
    new = [("dieu", "ins", "Bảo lãnh thực hiện hợp đồng", "ins"),
           ("kh", "Bên B nộp bảo lãnh thực hiện hợp đồng trị giá 5% giá hợp đồng trong vòng 10 ngày kể từ ngày ký.", "ins1"),
           ("kh", "Bảo lãnh được hoàn trả sau khi nghiệm thu toàn bộ công việc.", "ins2")]
    for k, b in enumerate(new): n.insert(i + k, b)
    E(t, kind="ARTICLE_ADDED", node="ins")
    E(t, kind="RENUMBER_CASCADE", first_old=5, shift=1)
    E(t, kind="XREF_TARGET_RENUMBERED", rows=["price2", "pay2", "prog2", "fin2"])
    return o, n, t

def p04():  # multiple edits in one clause + separate type edits
    o = base(4, 3); n = copy.deepcopy(o); t = T()
    # one clause with money + percent + date + negation + modality
    settext(o, "pay1", lambda x: "Bên A phải tạm ứng 30% giá hợp đồng tương ứng 750.000.000 đồng trong vòng 15 ngày kể từ ngày ký và Bên B không phải nộp bảo lãnh tạm ứng trước ngày 01/10/2026.")
    settext(n, "pay1", lambda x: "Bên A có thể tạm ứng 20% giá hợp đồng tương ứng 500.000.000 đồng trong vòng 45 ngày kể từ ngày ký và Bên B phải nộp bảo lãnh tạm ứng trước ngày 15/11/2026.")
    E(t, kind="MULTI", node="pay1", expect=["MONEY", "PERCENT", "DURATION", "DATE", "NEG_REMOVED(không phải->phải)", "MODALITY(phải->có thể)"], prio="CRITICAL")
    sub(n, "price1", "2.500.000.000 đồng (hai tỷ năm trăm triệu đồng)", "2.800.000.000 đồng (hai tỷ năm trăm triệu đồng)")
    E(t, kind="MONEY_CHANGE_DIGITS_ONLY_words_stale", node="price1", prio="CRITICAL", note="digits changed, words unchanged")
    sub(n, "chg1", "8%", "18%"); E(t, kind="PERCENT", node="chg1", prio="CRITICAL")
    sub(n, "war1", "24 tháng", "12 tháng"); E(t, kind="DURATION", node="war1", prio="HIGH")
    sub(n, "prog1", "30/09/2026", "30/10/2026"); E(t, kind="DATE", node="prog1", prio="HIGH")
    return o, n, t

def p05():  # negation / modality flips
    o = base(5, 3); n = copy.deepcopy(o); t = T()
    sub(n, "dA2", "không được tự ý", "được tự ý"); E(t, kind="NEG_REMOVED", node="dA2", prio="CRITICAL")
    sub(n, "dB2", "không được chuyển nhượng", "được chuyển nhượng"); E(t, kind="NEG_REMOVED", node="dB2", prio="CRITICAL")
    sub(n, "price2", "không được điều chỉnh", "không được điều chỉnh"[:0] + "được điều chỉnh"); E(t, kind="NEG_REMOVED", node="price2", prio="CRITICAL")
    sub(n, "dB1", "phải bố trí", "có thể bố trí"); E(t, kind="MODALITY", node="dB1", prio="CRITICAL")
    sub(n, "acc2", "phải ký", "không phải ký"); E(t, kind="NEG_ADDED", node="acc2", prio="CRITICAL")
    sub(n, "dA1", "phải bàn giao", "có thể bàn giao"); E(t, kind="MODALITY", node="dA1", prio="CRITICAL")
    sub(n, "war3", "Bên B chịu mọi chi phí", "Bên B không chịu mọi chi phí"); E(t, kind="NEG_ADDED", node="war3", prio="CRITICAL")
    sub(n, "conf2", "không được tiết lộ", "có quyền tiết lộ"); E(t, kind="NEG_REMOVED+MODALITY", node="conf2", prio="CRITICAL")
    sub(n, "ter1", "có quyền đơn phương", "không có quyền đơn phương"); E(t, kind="NEG_ADDED", node="ter1", prio="CRITICAL")
    sub(n, "pay3", "phải thanh toán", "có nghĩa vụ thanh toán"); E(t, kind="MODALITY_SYNONYM", node="pay3", prio="MEDIUM?")
    return o, n, t

def p06():  # near-duplicates
    o = base(6, 3)
    # add pairs of near-identical clauses in dutyA/dutyB
    def dup(B, party, other, key):
        i = idx(B, "dB4")
        return
    # insert near-duplicate clauses into both dutyA and dutyB, differing only in party/number
    for B in (o,):
        i = idx(B, "dA4")
        B.insert(i + 1, ("kh", "Bên A phải thông báo bằng văn bản cho Bên B trước 07 ngày về mọi thay đổi người đại diện theo pháp luật.", "nd1"))
        B.insert(i + 2, ("kh", "Bên A phải thông báo bằng văn bản cho Bên B trước 07 ngày về mọi thay đổi địa chỉ trụ sở chính.", "nd2"))
        i = idx(B, "dB4")
        B.insert(i + 1, ("kh", "Bên B phải thông báo bằng văn bản cho Bên A trước 07 ngày về mọi thay đổi người đại diện theo pháp luật.", "nd3"))
        B.insert(i + 2, ("kh", "Bên B phải thông báo bằng văn bản cho Bên A trước 07 ngày về mọi thay đổi địa chỉ trụ sở chính.", "nd4"))
    n = copy.deepcopy(o); t = T()
    sub(n, "nd2", "trước 07 ngày", "trước 03 ngày"); E(t, kind="DURATION", node="nd2", prio="HIGH")
    sub(n, "nd3", "Bên B phải", "Bên B không phải"); E(t, kind="NEG_ADDED", node="nd3", prio="CRITICAL")
    return o, n, t

def p07():  # references to targets that move/renumber; annex swap
    o = base(7, 3); n = copy.deepcopy(o); t = T()
    # move Điều 'penalty' before 'progress' (so the refs 'theo Điều 10' becomes Điều 6 etc)
    ip = idx(n, "penalty"); iw = idx(n, "warranty")
    blk = n[ip:iw]; del n[ip:iw]
    j = idx(n, "progress"); n[j:j] = blk
    E(t, kind="ARTICLE_MOVED", node="penalty")
    # swap annexes: Phụ lục 2 before 1
    i1 = idx(n, "pl1"); i2 = idx(n, "pl2")
    a1 = n[i1:i2]; a2 = n[i2:]
    n[i1:] = a2 + a1
    E(t, kind="ANNEX_SWAPPED", node=["pl1", "pl2"])
    return o, n, t

def p08():  # table changes + prose changes
    o = base(8, 3); n = copy.deepcopy(o); t = T()
    sub(n, "pay1", "30%", "35%"); E(t, kind="PERCENT", node="pay1", prio="CRITICAL")
    i = idx(n, "tb1"); b = list(n[i])
    rows = [r[:] for r in b[2]]
    rows[1][2] = "05"; rows[1][4] = "600.000.000"
    rows[3][3] = "99.000.000"
    rows.append(["5", "Chạy thử", "01", "10.000.000", "10.000.000"])
    b[2] = rows; n[i] = tuple(b)
    E(t, kind="TABLE_CELLS", node="tb1", cells=["r1.qty 04->05", "r1.amount", "r3.price", "row5 added"])
    i = idx(n, "tb2"); b = list(n[i]); rows = [r[:] for r in b[2]]
    rows[2][2] = "35%"; rows[4][2] = "0%"; b[2] = rows; n[i] = tuple(b)
    E(t, kind="TABLE_CELLS", node="tb2", cells=["r2 40->35%", "r4 5%->0%"])
    return o, n, t

def mixed_tables(B, k0):
    # insert prose + many tables after several articles
    return B

def p09():  # mixed: prose + clauses + many tables
    o = base(9, 3)
    def addtab(B, after, id_, cap, rows):
        i = idx(B, after); B.insert(i + 1, ("table", cap, rows, id_))
    tabs = {
        "scope4": ("Bảng 3. Danh mục thiết bị chính", [["Mã","Tên thiết bị","SL","Công suất (kW)"],["P-01","Bơm ly tâm","04","22"],["P-02","Bơm chìm","02","15"],["V-01","Van điều khiển","08","0,5"]]),
        "price3": ("Bảng 4. Cơ cấu giá", [["Hạng mục","Giá trị (đồng)","Tỷ lệ"],["Thiết bị","2.000.000.000","80%"],["Lắp đặt","300.000.000","12%"],["Khác","200.000.000","8%"]]),
        "progress": None,
        "prog4": ("Bảng 5. Mốc tiến độ", [["Mốc","Ngày","Ghi chú"],["Ký hợp đồng","01/07/2026","-"],["Giao thiết bị","15/08/2026","Đợt 1"],["Hoàn thành","30/09/2026","-"]]),
        "dA4": ("Bảng 6. Phạm vi cung cấp của Bên A", [["Nội dung","Trách nhiệm","Thời hạn"],["Mặt bằng","Bên A","07 ngày"],["Điện nước","Bên A","Suốt dự án"]]),
        "war4": ("Bảng 7. Thời hạn bảo hành", [["Thiết bị","Thời hạn (tháng)"],["Bơm","24"],["Tủ điện","18"],["Van","12"]]),
        "ter3": ("Bảng 8. Phạt vi phạm", [["Vi phạm","Mức phạt","Tối đa"],["Chậm tiến độ","0,1%/ngày","8%"],["Chậm thanh toán","0,05%/ngày","-"]]),
    }
    for k, v in tabs.items():
        if v: addtab(o, k, "t_" + k, v[0], v[1])
    # preamble prose at start
    o.insert(0, ("p", "Hôm nay, ngày 01 tháng 07 năm 2026, tại Hà Nội, chúng tôi gồm: Bên A là Công ty Cổ phần Cấp thoát nước Đô thị (sau đây gọi là Bên A) và Bên B là Công ty TNHH Thiết bị Công nghiệp Việt (sau đây gọi là Bên B). Hai bên thống nhất ký kết hợp đồng với các điều khoản sau.", "pre"))
    n = copy.deepcopy(o); t = T()
    def tab(B, id_, f):
        i = idx(B, id_); b = list(B[i]); rows = [r[:] for r in b[2]]; f(rows); b[2] = rows; B[i] = tuple(b)
    tab(n, "t_scope4", lambda r: r[1].__setitem__(2, "06"))
    E(t, kind="TABLE_CELL", node="t_scope4", cell="P-01 SL 04->06", prio="HIGH")
    tab(n, "t_price3", lambda r: (r[1].__setitem__(1, "2.200.000.000"), r[1].__setitem__(2, "88%")))
    E(t, kind="TABLE_CELLS", node="t_price3")
    tab(n, "t_prog4", lambda r: r[3].__setitem__(1, "30/11/2026")); E(t, kind="TABLE_CELL", node="t_prog4", cell="Hoàn thành date")
    # t_dA4 unchanged; t_war4 changes; t_ter3 deleted
    tab(n, "t_war4", lambda r: r[1].__setitem__(1, "12")); E(t, kind="TABLE_CELL", node="t_war4")
    del n[idx(n, "t_ter3")]; E(t, kind="TABLE_DELETED", node="t_ter3")
    # new table inserted
    i = idx(n, "conf3"); n.insert(i + 1, ("table", "Bảng 9. Đầu mối liên hệ", [["Bên","Họ tên","Điện thoại"],["A","Nguyễn Văn An","0901234567"],["B","Trần Thị Bình","0912345678"]], "t_new"))
    E(t, kind="TABLE_ADDED", node="t_new")
    # prose change with number
    settext(n, "pre", lambda x: x.replace("ngày 01 tháng 07 năm 2026", "ngày 05 tháng 07 năm 2026")); E(t, kind="DATE_PREAMBLE", node="pre")
    sub(n, "pen1", "0,1%", "0,2%"); E(t, kind="PERCENT", node="pen1", prio="CRITICAL")
    return o, n, t

def p10():  # table inside clause text changes with text referencing table value
    o = base(10, 3); t = T()
    i = idx(o, "pay3")
    o.insert(i + 1, ("p", "Mức thanh toán từng đợt được quy định trong bảng sau đây:", "ptxt"))
    o.insert(i + 2, ("table", "", [["Đợt","Tỷ lệ","Thời hạn"],["1","30%","15 ngày"],["2","40%","30 ngày"],["3","30%","30 ngày"]], "tin"))
    n = copy.deepcopy(o)
    sub(n, "pay1", "30% giá hợp đồng", "40% giá hợp đồng"); E(t, kind="PERCENT", node="pay1", prio="CRITICAL")
    sub(n, "pay3", "trong vòng 30 ngày", "trong vòng 45 ngày"); E(t, kind="DURATION", node="pay3", prio="HIGH")
    j = idx(n, "tin"); b = list(n[j]); rows = [r[:] for r in b[2]]
    rows[1][1] = "40%"; rows[2][1] = "30%"; rows[3][2] = "45 ngày"; b[2] = rows; n[j] = tuple(b)
    E(t, kind="TABLE_CELLS", node="tin", cells=["30%->40%", "40%->30%", "30 ngày->45 ngày"])
    return o, n, t

def p11():  # money/percent format variations
    o = base(11, 3); n = copy.deepcopy(o); t = T()
    sub(n, "price1", "2.500.000.000 đồng", "2.500.000.000 VND"); E(t, kind="FORMAT_ONLY_currency", node="price1", note="unit đồng->VND; arguably format")
    sub(n, "pen2", "0,05%", "0.05%"); E(t, kind="FORMAT_ONLY_decimal_sep", node="pen2")
    sub(n, "pen1", "0,1%", "0,01%"); E(t, kind="PERCENT_1ORDER", node="pen1", prio="CRITICAL")
    sub(n, "pay2", "5%", "5 %"); E(t, kind="FORMAT_ONLY_space", node="pay2")
    sub(n, "chg1", "8%", "8,0%"); E(t, kind="FORMAT_ONLY_trailing0", node="chg1")
    sub(n, "pay1", "30%", "3%"); E(t, kind="PERCENT", node="pay1", prio="CRITICAL")
    sub(n, "war1", "24 tháng", "2 năm"); E(t, kind="DURATION_unit_equiv", node="war1", note="24 months == 2 years: equivalent")
    sub(n, "war2", "48 giờ", "2 ngày"); E(t, kind="DURATION_unit_equiv", node="war2")
    sub(n, "ter1", "30 ngày", "03 ngày"); E(t, kind="DURATION", node="ter1", prio="HIGH")
    return o, n, t

def p12():  # reflow noise only (render font/margins differ), + 2 edits
    o = base(12, 3); n = copy.deepcopy(o); t = T()
    sub(n, "pay3", "30 ngày", "60 ngày"); E(t, kind="DURATION", node="pay3", prio="HIGH")
    sub(n, "dA2", "không được", "được"); E(t, kind="NEG_REMOVED", node="dA2", prio="CRITICAL")
    t["old_render"] = {"fs": 10.5}; t["new_render"] = {"fs": 11.5, "margin": 14, "header": "HỢP ĐỒNG CUNG CẤP THIẾT BỊ VÀ DỊCH VỤ số 24/2026/HĐ-KT (bản ký)"}
    E(t, kind="REFLOW_NOISE_ONLY_everywhere_else")
    return o, n, t

def p13():  # unexplained numbers
    o = base(13, 3)
    i = idx(o, "scope2")
    o.insert(i + 1, ("kh", "Tài khoản nhận thanh toán của Bên B là số 0123456789 tại Ngân hàng Công thương, chi nhánh Hà Nội; mã số thuế 0101234567.", "acct"))
    o.insert(i + 2, ("kh", "Quy cách thiết bị: bơm công suất 22 kW, lưu lượng 450 m3/h, cột áp 35 m, đường kính ống 300 mm.", "spec"))
    o.insert(i + 3, ("kh", "Hợp đồng áp dụng Nghị định 37/2015/NĐ-CP và Thông tư 08/2016/TT-BXD khi nghiệm thu.", "law"))
    n = copy.deepcopy(o); t = T()
    sub(n, "acct", "0123456789", "0123465789"); E(t, kind="UNEXPLAINED_NUMBER", node="acct", prio="HIGH+")
    sub(n, "spec", "450 m3/h", "540 m3/h"); E(t, kind="UNEXPLAINED_NUMBER", node="spec")
    sub(n, "spec", "35 m", "53 m"); E(t, kind="UNEXPLAINED_NUMBER", node="spec")
    sub(n, "law", "37/2015", "73/2015"); E(t, kind="UNEXPLAINED_NUMBER", node="law")
    sub(n, "fin1", "04 bản", "06 bản"); E(t, kind="UNEXPLAINED_NUMBER", node="fin1")
    sub(n, "ter2", "trong vòng 20 ngày", "trong vòng hai mươi lăm ngày"); E(t, kind="DURATION_words", node="ter2")
    sub(n, "prog2", "{D:penalty}", "{D:warranty}"); E(t, kind="XREF_TARGET_CHANGED", node="prog2", prio="HIGH")
    return o, n, t

def p14():  # kitchen sink long
    o = base(14, 6); 
    o2 = base(14, 6); n = copy.deepcopy(o); t = T()
    def mv(B, id_, after):
        i = idx(B, id_); blk = B.pop(i); j = idx(B, after); B.insert(j + 1, blk)
    mv(n, "war3", "dB3"); E(t, kind="MOVE", node="war3")
    sub(n, "war3", "Bên B chịu mọi chi phí", "Bên B chịu chi phí"); E(t, kind="MOVE+EDIT", node="war3", note="moved and modified (minor: 'mọi' removed)")
    sub(n, "pay1", "30%", "20%"); E(t, kind="PERCENT", node="pay1")
    sub(n, "dA2", "không được", "được"); E(t, kind="NEG_REMOVED", node="dA2")
    # insert article => cascade
    i = idx(n, "dutyA")
    n[i:i] = [("dieu", "ins", "Quản lý chất lượng", "ins"), ("kh", "Bên B phải thiết lập hệ thống quản lý chất lượng và báo cáo hàng tháng cho Bên A.", "ins1")]
    E(t, kind="ARTICLE_ADDED", node="ins")
    # split
    i = idx(n, "scope2"); tx = n[i][1]
    n[i] = ("kh", "Mọi thay đổi phạm vi công việc phải được lập thành văn bản phụ lục hợp đồng.", "scope2")
    n.insert(i + 1, ("kh", "Phụ lục hợp đồng phải được hai bên ký xác nhận trước khi thực hiện.", "scope2b")); E(t, kind="SPLIT", node="scope2")
    # table edits
    i = idx(n, "tb2"); b = list(n[i]); rows = [r[:] for r in b[2]]; rows[1][2] = "20%"; rows[2][2] = "50%"; b[2] = rows; n[i] = tuple(b)
    E(t, kind="TABLE_CELLS", node="tb2")
    # annex swap
    i1 = idx(n, "pl1"); i2 = idx(n, "pl2"); a1 = n[i1:i2]; a2 = n[i2:]; n[i1:] = a2 + a1; E(t, kind="ANNEX_SWAP")
    # delete an article
    s = idx(n, "terminate"); e = idx(n, "ch4"); del n[s:e]; E(t, kind="ARTICLE_DELETED", node="terminate")
    return o, n, t

def p15():  # clause deletion renumbering within article, swap order, point reorder
    o = base(15, 3)
    i = idx(o, "dB3")
    o.insert(i + 1, ("pt", "Hồ sơ an toàn lao động của từng nhân sự tham gia thi công.", "pa"))
    o.insert(i + 2, ("pt", "Chứng chỉ vận hành thiết bị nâng hạ do cơ quan có thẩm quyền cấp.", "pb"))
    o.insert(i + 3, ("pt", "Phương án ứng phó sự cố môi trường tại công trường.", "pc"))
    n = copy.deepcopy(o); t = T()
    # delete clause dA2 (renumbers dA3->2 etc.)
    del n[idx(n, "dA2")]; E(t, kind="CLAUSE_DELETED", node="dA2")
    # swap order dB1 <-> dB2
    i = idx(n, "dB1"); j = idx(n, "dB2"); n[i], n[j] = n[j], n[i]; E(t, kind="SWAP", nodes=["dB1", "dB2"])
    # reorder points a<->c
    i = idx(n, "pa"); j = idx(n, "pc"); n[i], n[j] = n[j], n[i]; E(t, kind="POINT_REORDER", nodes=["pa", "pc"])
    # add clause
    i = idx(n, "war2"); n.insert(i + 1, ("kh", "Bên A được quyền thuê đơn vị thứ ba khắc phục sự cố nếu Bên B không khắc phục đúng hạn, chi phí do Bên B chịu.", "newk")); E(t, kind="CLAUSE_ADDED", node="newk")
    return o, n, t

PAIRS = {"01-moves": p01, "02-split-merge": p02, "03-renumber": p03, "04-multi-edit": p04, "05-negation": p05, "06-neardup": p06,
         "07-refs-annex": p07, "08-tables-prose": p08, "09-mixed-tables": p09, "10-table-in-clause": p10, "11-formats": p11,
         "12-reflow": p12, "13-unexplained": p13, "14-kitchen": p14, "15-deletes-order": p15}

if __name__ == "__main__":
    only = sys.argv[1:]
    for name, f in PAIRS.items():
        if only and not any(name.startswith(x) for x in only): continue
        o, n, t = f()
        t["labels_old"] = labels(o); t["labels_new"] = labels(n)
        kw = {k: t.pop(k) for k in ("old_render", "new_render") if k in t}
        pages = gen.write_pair(name, o, n, t, **kw)
        print(name, pages)
