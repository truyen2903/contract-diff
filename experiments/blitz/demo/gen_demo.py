"""Demo pair generator. Run: /usr/bin/python3 gen_demo.py  (needs cairo/gi). Reuses experiments/blitz/p2/{gen,content}.py"""
import sys, copy, random, shutil
from pathlib import Path
HERE = Path(__file__).resolve().parent
P2 = HERE.parent / "p2"
sys.path.insert(0, str(P2))
import gen, content as C
from content import base, sub, settext, idx
gen.OUT = HERE / "pairs"
BL = HERE.parent / "pairs"

def mv(B, id_, after):
    i = idx(B, id_); blk = B.pop(i); j = idx(B, after); B.insert(j + 1, blk)

def d01():  # text diff: many semantic changes
    o = base(101, 3); n = copy.deepcopy(o)
    sub(n, "price1", "2.500.000.000 đồng (hai tỷ năm trăm triệu đồng)", "2.900.000.000 đồng (hai tỷ chín trăm triệu đồng)")
    sub(n, "pay1", "30%", "10%")
    sub(n, "pen1", "0,1%", "0,01%"); sub(n, "pen1", "8%", "18%")
    sub(n, "pen2", "0,05%", "0,5%")
    sub(n, "dA2", "không được tự ý", "được tự ý")
    sub(n, "dB2", "không được chuyển nhượng", "được chuyển nhượng")
    sub(n, "dB1", "phải bố trí", "có thể bố trí")
    sub(n, "acc2", "phải ký", "không phải ký")
    sub(n, "ter1", "có quyền đơn phương", "không có quyền đơn phương")
    sub(n, "prog1", "30/09/2026", "30/03/2027")
    sub(n, "pay3", "30 ngày", "90 ngày")
    sub(n, "war1", "24 tháng", "12 tháng")
    sub(n, "war2", "48 giờ", "10 ngày")
    sub(n, "chg1", "8%", "15%")
    sub(n, "conf1", "05 năm", "01 năm")
    sub(n, "dis2", "Tòa án nhân dân có thẩm quyền tại nơi Bên A", "Trung tâm Trọng tài Quốc tế Việt Nam (VIAC) tại")
    sub(n, "fin1", "04 bản", "02 bản")
    sub(n, "pay2", "5%", "0%")
    return o, n

def d02():  # structured: moves + renumber + split/merge
    o = base(102, 3); n = copy.deepcopy(o)
    for id_, after in [("war3", "dB3"), ("dis3", "pen3"), ("price3", "scope4"), ("conf3", "def3")]:
        mv(n, id_, after)
    # article moved: penalty before progress (renumber cascade)
    ip = idx(n, "penalty"); iw = idx(n, "warranty"); blk = n[ip:iw]; del n[ip:iw]; j = idx(n, "progress"); n[j:j] = blk
    # insert new article -> renumber + stale refs
    j = idx(n, "dutyA"); n.insert(j, ("dieu", "newart", "Bảo hiểm công trình", "newart"))
    n.insert(j + 1, ("kh", "Bên B phải mua bảo hiểm mọi rủi ro xây dựng với mức tối thiểu 10% giá hợp đồng trong suốt thời gian thi công.", "ins1"))
    # split dB1 ; merge pen1+pen2? (merge acc1/acc2 in new)
    i = idx(n, "dB1")
    n[i] = ("kh", "Bên B phải bố trí đủ nhân lực để hoàn thành công việc đúng tiến độ.", "dB1")
    n.insert(i + 1, ("kh", "Bên B phải bố trí đủ thiết bị thi công để hoàn thành công việc đúng tiến độ.", "dB1b"))
    a = o[idx(o, "war1")][1]; b = o[idx(o, "war2")][1]
    i = idx(n, "war1"); n[i] = ("kh", a + " " + b, "war1"); del n[idx(n, "war2")]
    sub(n, "dis1", "30 ngày", "45 ngày")
    sub(n, "pay3", "30 ngày", "45 ngày")
    # delete clause
    del n[idx(n, "ter2")]
    return o, n

def d04():  # mixed: prose + clauses + tables, annex moved
    sys.path.insert(0, str(P2)); import pairs
    o = base(104, 3)
    def addtab(B, after, id_, cap, rows):
        i = idx(B, after); B.insert(i + 1, ("table", cap, rows, id_))
    tabs = {
        "scope4": ("Bảng 3. Danh mục thiết bị chính", [["Mã","Tên thiết bị","SL","Công suất (kW)"],["P-01","Bơm ly tâm","04","22"],["P-02","Bơm chìm","02","15"],["V-01","Van điều khiển","08","0,5"]]),
        "price3": ("Bảng 4. Cơ cấu giá", [["Hạng mục","Giá trị (đồng)","Tỷ lệ"],["Thiết bị","2.000.000.000","80%"],["Lắp đặt","300.000.000","12%"],["Khác","200.000.000","8%"]]),
        "prog4": ("Bảng 5. Mốc tiến độ", [["Mốc","Ngày","Ghi chú"],["Ký hợp đồng","01/07/2026","-"],["Giao thiết bị","15/08/2026","Đợt 1"],["Hoàn thành","30/09/2026","-"]]),
        "dA4": ("Bảng 6. Phạm vi cung cấp của Bên A", [["Nội dung","Trách nhiệm","Thời hạn"],["Mặt bằng","Bên A","07 ngày"],["Điện nước","Bên A","Suốt dự án"]]),
        "war4": ("Bảng 7. Thời hạn bảo hành", [["Thiết bị","Thời hạn (tháng)"],["Bơm","24"],["Tủ điện","18"],["Van","12"]]),
        "ter3": ("Bảng 8. Phạt vi phạm", [["Vi phạm","Mức phạt","Tối đa"],["Chậm tiến độ","0,1%/ngày","8%"],["Chậm thanh toán","0,05%/ngày","-"]]),
    }
    for k, v in tabs.items(): addtab(o, k, "t_" + k, v[0], v[1])
    o.insert(0, ("p", "Hôm nay, ngày 01 tháng 07 năm 2026, tại Hà Nội, chúng tôi gồm: Bên A là Công ty Cổ phần Cấp thoát nước Đô thị và Bên B là Công ty TNHH Thiết bị Công nghiệp Việt. Hai bên thống nhất ký kết hợp đồng với các điều khoản sau.", "pre"))
    n = copy.deepcopy(o)
    def tab(B, id_, f):
        i = idx(B, id_); b = list(B[i]); rows = [r[:] for r in b[2]]; f(rows); b[2] = rows; B[i] = tuple(b)
    tab(n, "t_t_scope4" if False else "t_scope4", lambda r: r[1].__setitem__(2, "06"))
    tab(n, "t_price3", lambda r: (r[1].__setitem__(1, "2.200.000.000"), r[1].__setitem__(2, "88%")))
    tab(n, "t_prog4", lambda r: r[3].__setitem__(1, "30/11/2026"))
    tab(n, "t_war4", lambda r: r[1].__setitem__(1, "12"))
    del n[idx(n, "t_ter3")]
    i = idx(n, "conf3"); n.insert(i + 1, ("table", "Bảng 9. Đầu mối liên hệ", [["Bên","Họ tên","Điện thoại"],["A","Nguyễn Văn An","0901234567"],["B","Trần Thị Bình","0912345678"]], "t_new"))
    settext(n, "pre", lambda x: x.replace("ngày 01 tháng 07", "ngày 05 tháng 07"))
    sub(n, "pen1", "0,1%", "0,2%")
    sub(n, "pay1", "30%", "20%")
    # annex moved: pl2 before pl1
    i1 = idx(n, "pl1"); i2 = idx(n, "pl2"); a1 = n[i1:i2]; a2 = n[i2:]; n[i1:] = a2 + a1
    return o, n

def d05(nf=23):  # long contract; nf=23 -> 31 pages
    rng = random.Random(5)
    o = base(105, nf)
    # extra tables after many articles
    def addtab(B, after, id_, cap, rows):
        i = idx(B, after); B.insert(i + 1, ("table", cap, rows, id_))
    tabk = 0
    for key in ["scope4","price3","prog4","dA4","dB4","acc4","pen3","war4","ter3","dis3","fin3","conf3"]:
        tabk += 1
        rows = [["STT","Hạng mục","ĐVT","Số lượng","Đơn giá (đồng)"]]
        for r in range(1, 9):
            rows.append([str(r), f"Vật tư thiết bị loại {tabk}-{r}", rng.choice(["cái","bộ","m","kg"]), f"{rng.randint(2,90):02d}", f"{rng.randint(5,990)*10000:,}".replace(",", ".")])
        addtab(o, key, f"lt{tabk}", f"Bảng {tabk+2}. Danh mục nhóm {tabk}", rows)
    # extra annexes at end
    for a in range(3, 9):
        o.append(("phuluc", f"pl{a}", f"Bảng kê chi tiết nhóm {a}", True, f"pl{a}"))
        rows = [["Mã","Nội dung","Số lượng","Thành tiền (đồng)"]]
        for r in range(1, 25):
            rows.append([f"M{a}{r:02d}", f"Hạng mục chi tiết {a}.{r}", f"{rng.randint(1,50):02d}", f"{rng.randint(10,900)*1000000:,}".replace(",", ".")])
        o.append(("table", f"Bảng PL{a}. Chi tiết", rows, f"lta{a}"))
    n = copy.deepcopy(o)
    def tab(B, id_, f):
        i = idx(B, id_); b = list(B[i]); rows = [r[:] for r in b[2]]; f(rows); b[2] = rows; B[i] = tuple(b)
    for k in (1, 3, 5, 7, 9, 11):
        tab(n, f"lt{k}", lambda r: (r[2].__setitem__(3, "99"), r[4].__setitem__(4, "1.234.000")))
    for a in (3, 5, 7):
        tab(n, f"lta{a}", lambda r: (r[3].__setitem__(3, "7.700.000.000"), r.pop(10)))
    sub(n, "price1", "2.500.000.000", "2.750.000.000"); sub(n, "pay1", "30%", "20%"); sub(n, "pen1", "0,1%", "0,3%")
    sub(n, "dA2", "không được tự ý", "được tự ý"); sub(n, "war1", "24 tháng", "18 tháng"); sub(n, "ter1", "30 ngày", "10 ngày")
    sub(n, "dis2", "tại nơi Bên A", "tại nơi Bên B")
    mv(n, "dB3", "dA3"); mv(n, "acc2", "pay3")
    ip = idx(n, "penalty"); iw = idx(n, "warranty"); blk = n[ip:iw]; del n[ip:iw]; j = idx(n, "progress"); n[j:j] = blk
    i1 = idx(n, "pl3"); i2 = idx(n, "pl4"); a3 = n[i1:i2]; del n[i1:i2]; n.extend(a3)  # annex 3 moved to end
    return o, n

if __name__ == "__main__":
    if len(sys.argv) > 3 and sys.argv[1] == "long":
        o, n = d05(int(sys.argv[2])); print(gen.write_pair(sys.argv[3], o, n, {})); sys.exit()
    for name, f in [("01-text-semantic", d01), ("02-structured-moves", d02), ("04-mixed-annex-moved", d04), ("05-long-contract", d05)]:
        o, n = f(); print(name, gen.write_pair(name, o, n, {}))
    for src, dst in [("37-hang-hoa-cntt-yeu-cau-ky-thuat", "03-table-heavy-noise"), ("26-hoa-chat-xet-nghiem", "06-table-borderless-multipage"), ("38-mau-phu-luc-bao-gia-14-cot", "07-table-wide-14col"), ("35-mau-bao-gia-thiet-bi-y-te", "08-table-grouped-header")]:
        d = HERE / "pairs" / dst; d.mkdir(parents=True, exist_ok=True)
        for s in ("old", "new"): shutil.copy(BL / src / f"{s}.pdf", d / f"{s}.pdf")
