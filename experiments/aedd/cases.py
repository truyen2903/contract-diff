"""Invented Vietnamese text; no fixtures, pilot data, engine output or randomness.

Gold uses half-open Python character offsets into the original input strings.
CONTENT marks changed text, LABEL marks numbering, MOVE marks relocated text,
and ADD/DELETE mark text present on only one side. Split/merge gold describes
the relocated sentence and the inserted/deleted clause label. Unchanged text
has no gold, including numeric lines that must remain ordinary body text.
"""


def _span(text, fragment):
    if fragment is None:
        return None
    fragment, occurrence = fragment if isinstance(fragment, tuple) else (fragment, 0)
    if not fragment.strip():
        raise ValueError("gold span must contain non-whitespace text")
    start = 0
    for _ in range(occurrence + 1):
        start = text.index(fragment, start)
        end = start + len(fragment)
        start = end
    return {"start": end - len(fragment), "end": end}


def get_cases():
    """Return fresh case dictionaries, in a fixed order, with independently set gold."""
    cases = []

    def add(category, old, new, changes=(), expected_structure=None):
        cases.append({
            "id": f"dev_{category}", "category": category,
            "old_text": old, "new_text": new,
            "gold": [{"kind": kind, "old_span": _span(old, before),
                      "new_span": _span(new, after)} for kind, before, after in changes],
        })
        if expected_structure is not None:
            cases[-1]["expected_structure"] = {
                side: [list(node) for node in expected_structure] for side in ("old", "new")}

    base = "Điều 1: Lưu mẫu\n1. Bên lưu giữ niêm phong hộp mẫu màu lam."
    add("identical", base, base)
    add("one_character", base, base.replace("lam", "cam"), [("CONTENT", ("l", 1), "c")])
    old = "Điều 1: Phí kiểm đếm\n1. Phí cho một lượt kiểm đếm là 17.400.000 đồng."
    add("money", old, old.replace("17.400.000", "19.800.000"),
        [("CONTENT", "17.400.000", "19.800.000")])
    old = "Điều 1: Gửi biên nhận\n1. Bên nhận gửi biên nhận trong 13 ngày làm việc."
    add("deadline", old, old.replace("13", "18"), [("CONTENT", "13", "18")])
    old = "Điều 1: Mở hộp\n1. Bên trông mẫu được mở hộp sau khi ghi sổ."
    new = old.replace("được", "không được")
    add("negation_added", old, new, [("CONTENT", None, "không")])
    add("negation_removed", new, old, [("CONTENT", "không", None)])

    old = "Điều 3: Ca trực\nBên trực bàn giao chìa khóa vào buổi sáng."
    new = old.replace("Điều 3", "Điều 4").replace("sáng", "chiều")
    add("article_renumber_edit", old, new,
        [("LABEL", "3", "4"), ("CONTENT", "sáng", "chiều")])
    add("article_renumber_only", old, old.replace("Điều 3", "Điều 4"), [("LABEL", "3", "4")])
    old = "Điều 1: Bọc mẫu\n1. Bên đóng gói dùng giấy màu tím để bọc mẫu."
    new = old.replace("\n1.", "\n2.").replace("tím", "nâu")
    add("clause_renumber_edit", old, new,
        [("LABEL", ("1", 1), "2"), ("CONTENT", "tím", "nâu")])
    add("clause_renumber_only", old, old.replace("\n1.", "\n2."),
        [("LABEL", ("1", 1), "2")])

    short = "Điều 1: Tem\nBên giữ dán tem xanh."
    second = "Điều 2: Sổ kho\nBên phụ trách ghi đủ mã hộp, màu tem và vị trí kệ vào sổ kho trước lúc đóng cửa."
    third = "Điều 3: Khay mẫu\nKhay mẫu được đặt trên giá bằng gỗ và có nắp che để tránh bụi trong lúc chờ kiểm tra."
    add("moved_article", "\n".join((short, second, third)), "\n".join((second, third, short)),
        [("MOVE", short, short)])
    paragraph = "Bên phụ trách treo thẻ màu cam."
    stable = "Bên nhận ghi đủ số khay và tình trạng niêm phong vào sổ, sau đó chuyển sổ cho người giữ cửa."
    prefix = "Điều 1: Trật tự thao tác\n"
    add("moved_paragraph", prefix + paragraph + "\n" + stable, prefix + stable + "\n" + paragraph,
        [("MOVE", paragraph, paragraph)])

    first = "Bên giữ trải khăn lót trên bàn."
    last = "Bên nhận đặt khay lên khăn lót."
    old = f"Điều 1: Xếp khay\n1. {first} {last}"
    new = f"Điều 1: Xếp khay\n1. {first}\n2. {last}"
    add("split", old, new, [("MOVE", last, last), ("LABEL", None, "2")])
    add("merge", new, old, [("MOVE", last, last), ("LABEL", "2", None)])
    duplicate = "Bên giữ kiểm tra mép hộp trước khi xếp kệ."
    bridge = "Bên giao đặt phiếu màu hồng cạnh hộp."
    closing = "Người nhận cất bút vào ngăn cuối bàn."
    prefix = "Điều 1: Kiểm tra lặp\n"
    old = prefix + "\n".join((duplicate, bridge, closing))
    new = prefix + "\n".join((duplicate, bridge, duplicate, closing))
    add("duplicates", old, new, [("ADD", None, (duplicate, 1))])

    old = "Hai bên thử bảo quản hạt giống trong lọ gốm.\nNgười giữ thay giấy hút ẩm vào mỗi thứ ba."
    add("no_articles", old, old.replace("thứ ba", "thứ sáu"), [("CONTENT", "ba", "sáu")])
    old = "Điều 1: Phiếu màu\n1. Bên giữ xếp phiếu theo màu.\n2.Tên người nhận\nBên giao ghi tên bằng mực tím."
    add("heading_no_space", old, old.replace("mực tím", "mực đen"), [("CONTENT", "tím", "đen")],
        expected_structure=[("ARTICLE", "Điều 1"), ("CLAUSE", "1"), ("CLAUSE", "2")])
    old = ("Điều 1: Số liệu thử\n1. Hệ số đo được ghi ở các dòng sau.\n"
           "2.75 milimét là độ dày tấm lót.\n07.11.2034 là ngày thay tấm lót.\n"
           "6.240.000 đồng là phí đo thử.\nBên giữ chép số liệu vào bìa xanh.")
    add("numeric_non_headings", old, old.replace("bìa xanh", "bìa đỏ"), [("CONTENT", "xanh", "đỏ")],
        expected_structure=[("ARTICLE", "Điều 1"), ("CLAUSE", "1")])
    old = ("Điều 1: Quy trình kiểm tra nhãn của từng hộp mẫu tại khu lưu trữ phía đông và cách ghi "
           "nhận tình trạng kệ trước giờ đóng cửa; bên trực đọc từng mã hộp, đối chiếu màu nhãn "
           "với phiếu rồi ghi kết quả bằng bút chì màu xanh vào sổ theo dõi riêng.")
    add("long_inline", old, old.replace("màu xanh", "màu đỏ"), [("CONTENT", "xanh", "đỏ")])
    rows = ("Mã | Loại khay | Số lượng", "K7 | Khay tre | 14", "K9 | Khay gốm | 28", "K4 | Khay giấy | 37")
    prefix = "Điều 1: Danh mục khay\n"
    add("table_reorder", prefix + "\n".join(rows), prefix + "\n".join((rows[0], rows[2], rows[3], rows[1])),
        [("MOVE", rows[1], rows[1])])

    articles = [f"Điều {i}: Kệ lưu mẫu mã {i}\n"
                f"1. Bên giữ ghi mã kệ {i} vào phiếu màu lam.\n"
                f"2. Bên nhận chụp nhãn kệ {i} trước khi mở khóa.\n"
                f"3. Bên giao đặt thẻ kệ {i} trong ngăn riêng." for i in range(1, 81)]
    old = "\n".join(articles)
    add("long_document", old, old.replace("nhãn kệ 47 trước", "nhãn kệ 47 sau"),
        [("CONTENT", ("trước", 46), ("sau", 0))])
    old = "Điều 1: Chăm vườn\nNgười chăm tỉa cành mận và gom lá vào giỏ tre."
    new = "Điều 1: Chuyển âm\nKỹ thuật viên cân chỉnh dải tần rồi xuất bản ghi tiếng chuông."
    add("unrelated", old, new, [("DELETE", old, None), ("ADD", None, new)])
    add("empty", "", "")
    add("whitespace", " \t\n  ", "\n\t ")
    add("empty_to_document", "", base, [("ADD", None, base)])
    add("document_to_empty", base, "", [("DELETE", base, None)])

    # 230 x 230 candidate pairs exceed the default 50,000 pair budget without huge input.
    old = "\n".join(f"Điều {i}: Kiểm kê ô {i}\nBên giữ kiểm đếm thùng tại ô {i} vào buổi sáng."
                    for i in range(1, 231))
    new = old.replace("sáng", "chiều")
    add("over_budget", old, new,
        [("CONTENT", ("sáng", i), ("chiều", i)) for i in range(230)])
    return cases
