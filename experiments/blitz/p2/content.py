import random, copy, re
SUBJ = ["Bên A", "Bên B"]
OBJ = ["hồ sơ nghiệm thu", "biên bản bàn giao", "bản vẽ hoàn công", "báo cáo tiến độ", "chứng chỉ chất lượng", "bảo lãnh thực hiện hợp đồng",
       "danh mục vật tư thiết bị", "kế hoạch an toàn lao động", "phương án vận chuyển", "hồ sơ pháp lý của dự án", "nhật ký thi công",
       "bảng tính khối lượng", "tài liệu hướng dẫn vận hành", "chứng nhận xuất xứ", "giấy phép môi trường", "báo cáo kiểm định"]
VERB = ["lập", "cung cấp", "kiểm tra", "phê duyệt", "lưu trữ", "xác nhận", "bổ sung", "hoàn thiện", "bảo quản", "chuyển giao", "rà soát", "ký xác nhận"]
TAIL = ["theo đúng quy định của pháp luật hiện hành", "phù hợp với tiêu chuẩn kỹ thuật đã thỏa thuận", "tại địa điểm do hai bên thống nhất",
        "kèm theo biên bản có chữ ký của đại diện hợp pháp", "mà không làm ảnh hưởng đến tiến độ chung của dự án",
        "trên cơ sở đề xuất bằng văn bản của bên còn lại", "theo mẫu biểu do bên giao thầu ban hành", "và chịu trách nhiệm trước cơ quan quản lý nhà nước"]
ADJ = ["Trong quá trình thực hiện hợp đồng,", "Khi có yêu cầu hợp lý,", "Sau khi hoàn thành từng giai đoạn,", "Trường hợp phát sinh sự kiện bất khả kháng,",
       "Để bảo đảm chất lượng công trình,", "Căn cứ vào kế hoạch đã được duyệt,", "Nếu có sai khác so với thiết kế,"]
def filler(rng, uid):
    s = rng.choice(SUBJ)
    return (f"{rng.choice(ADJ)} {s} {rng.choice(['có trách nhiệm','phải','chịu trách nhiệm'])} {rng.choice(VERB)} {rng.choice(OBJ)} "
            f"{rng.choice(TAIL)}. Mã tham chiếu nội bộ của nội dung này là HS-{uid:03d}.")

CH = [("Chương I", "Quy định chung"), ("Chương II", "Phạm vi công việc và giá trị hợp đồng"), ("Chương III", "Quyền và nghĩa vụ các bên"),
      ("Chương IV", "Bảo hành, phạt và bồi thường"), ("Chương V", "Điều khoản thi hành")]

def base(seed=1, nfiller=3):
    """Return list of blocks with ids as 3rd element for kh/pt/dieu."""
    rng = random.Random(seed)
    uid = [0]
    def F():
        uid[0] += 1; return filler(rng, uid[0])
    B = []
    def ch(i): B.append(("chuong", CH[i][0], CH[i][1], f"ch{i}"))
    def art(key, title): B.append(("dieu", key, title, key))
    def kh(id_, text): B.append(("kh", text, id_))
    def fk(id_):
        B.append(("kh", F(), id_))
        for k in range(nfiller):
            B.append(("kh", F(), f"{id_}_x{k}"))
    ch(0)
    art("def", "Giải thích từ ngữ")
    kh("def1", "Hợp đồng là văn bản này cùng toàn bộ các phụ lục kèm theo, trong đó {PL:pl1} là bảng khối lượng và {PL:pl2} là tiến độ thanh toán.")
    kh("def2", "Ngày hiệu lực là ngày hai bên cùng ký hợp đồng và Bên B nhận được thông báo bằng văn bản.")
    fk("def3")
    art("scope", "Phạm vi công việc")
    kh("scope1", "Bên B cung cấp thiết bị và thực hiện lắp đặt tại công trình trạm bơm theo danh mục thiết bị tại {PL:pl1}.")
    kh("scope2", "Mọi thay đổi phạm vi công việc phải được lập thành văn bản phụ lục hợp đồng và được hai bên ký xác nhận.")
    fk("scope3"); fk("scope4")
    ch(1)
    art("price", "Giá hợp đồng")
    kh("price1", "Giá hợp đồng là 2.500.000.000 đồng (hai tỷ năm trăm triệu đồng), đã bao gồm thuế giá trị gia tăng 10%.")
    kh("price2", "Giá hợp đồng không được điều chỉnh trừ các trường hợp quy định tại {D:changes} của hợp đồng này.")
    fk("price3")
    art("pay", "Thanh toán")
    kh("pay1", "Bên A tạm ứng 30% giá hợp đồng trong vòng 15 ngày kể từ ngày ký hợp đồng và nhận được bảo lãnh tạm ứng.")
    kh("pay2", "Bên A thanh toán đợt cuối 5% giá hợp đồng sau khi hết thời hạn bảo hành theo quy định tại {D:warranty}.")
    kh("pay3", "Bên A phải thanh toán trong vòng 30 ngày kể từ ngày nhận được hồ sơ thanh toán hợp lệ của Bên B.")
    fk("pay4")
    art("progress", "Tiến độ thực hiện")
    kh("prog1", "Bên B phải hoàn thành toàn bộ công việc trước ngày 30/09/2026 theo tiến độ chi tiết tại {PL:pl2}.")
    kh("prog2", "Mọi chậm trễ do lỗi của Bên B bị phạt theo quy định tại {D:penalty}.")
    fk("prog3"); fk("prog4")
    art("changes", "Điều chỉnh giá và tiến độ")
    kh("chg1", "Giá hợp đồng chỉ được điều chỉnh khi chỉ số giá vật liệu tăng quá 8% so với thời điểm ký hợp đồng.")
    kh("chg2", "Việc điều chỉnh tiến độ do Bên A đề xuất phải được thông báo cho Bên B trước 10 ngày.")
    fk("chg3")
    ch(2)
    art("dutyA", "Nghĩa vụ của Bên A")
    kh("dA1", "Bên A phải bàn giao mặt bằng thi công sạch trong vòng 7 ngày kể từ ngày hiệu lực.")
    kh("dA2", "Bên A không được tự ý thay đổi thiết kế đã phê duyệt mà không có sự đồng ý của Bên B.")
    kh("dA3", "Bên A có trách nhiệm cung cấp điện nước phục vụ thi công trong suốt thời gian thực hiện.")
    fk("dA4")
    art("dutyB", "Nghĩa vụ của Bên B")
    kh("dB1", "Bên B phải bố trí đủ nhân lực và thiết bị để hoàn thành công việc đúng tiến độ.")
    kh("dB2", "Bên B không được chuyển nhượng hợp đồng cho bên thứ ba khi chưa có văn bản chấp thuận của Bên A.")
    kh("dB3", "Bên B có trách nhiệm bảo đảm an toàn lao động và vệ sinh môi trường tại công trường.")
    fk("dB4")
    art("accept", "Nghiệm thu")
    kh("acc1", "Việc nghiệm thu được thực hiện theo từng giai đoạn với sự tham gia của đại diện hai bên.")
    kh("acc2", "Bên A phải ký biên bản nghiệm thu trong vòng 5 ngày làm việc kể từ ngày nhận được đề nghị nghiệm thu.")
    fk("acc3"); fk("acc4")
    ch(3)
    art("penalty", "Phạt vi phạm")
    kh("pen1", "Bên B chậm tiến độ bị phạt 0,1% giá trị phần việc chậm cho mỗi ngày chậm, tổng mức phạt không quá 8% giá hợp đồng.")
    kh("pen2", "Bên A chậm thanh toán phải trả lãi 0,05% số tiền chậm trả cho mỗi ngày chậm.")
    fk("pen3")
    art("warranty", "Bảo hành")
    kh("war1", "Thời hạn bảo hành thiết bị là 24 tháng kể từ ngày nghiệm thu bàn giao.")
    kh("war2", "Bên B phải khắc phục sự cố trong vòng 48 giờ kể từ khi nhận được thông báo của Bên A.")
    kh("war3", "Bên B chịu mọi chi phí bảo hành trừ các hư hỏng do lỗi sử dụng của Bên A.")
    fk("war4")
    art("terminate", "Chấm dứt hợp đồng")
    kh("ter1", "Mỗi bên có quyền đơn phương chấm dứt hợp đồng nếu bên kia vi phạm nghiêm trọng và không khắc phục trong vòng 30 ngày.")
    kh("ter2", "Khi chấm dứt hợp đồng, các bên phải thanh toán xong mọi nghĩa vụ tài chính trong vòng 20 ngày.")
    fk("ter3")
    ch(4)
    art("dispute", "Giải quyết tranh chấp")
    kh("dis1", "Mọi tranh chấp được giải quyết trước hết bằng thương lượng giữa hai bên trong vòng 30 ngày.")
    kh("dis2", "Nếu thương lượng không thành, tranh chấp được đưa ra Tòa án nhân dân có thẩm quyền tại nơi Bên A đặt trụ sở.")
    fk("dis3")
    art("final", "Điều khoản chung")
    kh("fin1", "Hợp đồng này có hiệu lực kể từ ngày ký và được lập thành 04 bản có giá trị pháp lý như nhau, mỗi bên giữ 02 bản.")
    kh("fin2", "Các điều khoản về bảo mật theo quy định tại {D:conf} vẫn có hiệu lực sau khi hợp đồng chấm dứt.")
    fk("fin3")
    art("conf", "Bảo mật thông tin")
    kh("conf1", "Mỗi bên có trách nhiệm giữ bí mật mọi thông tin kỹ thuật và thương mại của bên kia trong thời hạn 05 năm.")
    kh("conf2", "Bên nhận thông tin không được tiết lộ cho bên thứ ba trừ khi có yêu cầu của cơ quan nhà nước có thẩm quyền.")
    fk("conf3")
    B.append(("phuluc", "pl1", "Bảng khối lượng và đơn giá", False, "pl1"))
    B.append(("table", "Bảng 1. Khối lượng thiết bị", [["STT","Hạng mục","Số lượng","Đơn giá (đồng)","Thành tiền (đồng)"],
        ["1","Máy bơm ly tâm","04","120.000.000","480.000.000"],["2","Van một chiều","16","8.500.000","136.000.000"],
        ["3","Tủ điện điều khiển","02","95.000.000","190.000.000"],["4","Nhân công lắp đặt","120","450.000","54.000.000"]], "tb1"))
    B.append(("phuluc", "pl2", "Tiến độ thanh toán", False, "pl2"))
    B.append(("table", "Bảng 2. Các đợt thanh toán", [["Đợt","Nội dung","Tỷ lệ","Hạn thanh toán"],
        ["1","Tạm ứng","30%","15 ngày sau khi ký"],["2","Nghiệm thu thiết bị","40%","30 ngày"],["3","Nghiệm thu lắp đặt","25%","30 ngày"],["4","Giữ lại bảo hành","5%","24 tháng"]], "tb2"))
    return B

# helpers over block lists
def idx(B, id_):
    for i, b in enumerate(B):
        if len(b) > 2 and b[-1] == id_: return i
    raise KeyError(id_)
def settext(B, id_, f):
    i = idx(B, id_); b = list(B[i]); new = f(b[1]); assert new != b[1], (id_, b[1]); b[1] = new; B[i] = tuple(b)
def sub(B, id_, a, b2):
    def f(t):
        assert a in t, (id_, a, t); return t.replace(a, b2, 1)
    settext(B, id_, f)
def labels(B):
    """id -> label string e.g. 'Điều 5 khoản 2' for current numbering"""
    out = {}; n = 0; c = 0; cur = None
    for b in B:
        if b[0] == "dieu": n += 1; c = 0; out[b[-1]] = f"Điều {n}"
        elif b[0] == "kh": c += 1; out[b[-1]] = f"Điều {n} khoản {c}"
        elif b[0] == "pt": out[b[-1]] = f"Điều {n} khoản {c} điểm"
    return out
