#!/usr/bin/env python3
"""FINAL stress-test generator (extends gen_large.py).

Synthetic contracts with: thousands of clauses, 6..200 tables (7 columns incl. a free-text note column), annexes
(PHU LUC n, with own clauses + tables), boilerplate clauses repeated verbatim across articles, near-duplicate clauses,
running header + "Trang N / M" footer on every page, and injected edits recorded BEFORE any engine run:
prose numeric (money/percent/date/days/qty), prose negation flips, combined numeric+negation in one clause, table numeric
(qty/price), table note percent/date numeric, table note negation flips, simultaneous multi-cell edits in one row,
row add/delete/reorder, clause add/delete/move, annex move.
Real: concat of PDFs from real_contracts, real_contracts_h3, real_contracts_h4 (NEVER h5); NEW = pages deleted, swapped, duplicated.

usage: gen_final.py synth|real|all [sizes]
"""
import hashlib, json, random, sys, copy, xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLITZ = HERE.parent
sys.path.insert(0, str(BLITZ))
import render_cairo as rc  # noqa: E402
import cairo  # noqa: E402
from gi.repository import Pango, PangoCairo  # noqa: E402

import os
DATA = Path(os.environ.get("GEN_OUT") or HERE / "data" / "final")
SYN_SIZES = (10, 25, 50, 75, 100, 150, 200, 300, 500)
REAL_SIZES = (50, 100, 200)
SEED = 20261205
BOTTOM = 530

SUBJ = ["Bên A", "Bên B", "Nhà thầu", "Chủ đầu tư", "Tư vấn giám sát", "Đơn vị thi công", "Nhà cung cấp", "Bên giao thầu"]
VERB = ["có trách nhiệm", "phải", "cam kết", "được quyền", "đồng ý", "chịu trách nhiệm", "được phép"]
ACT = ["cung cấp hồ sơ hoàn công", "thanh toán đợt tiếp theo", "bảo quản vật tư tại công trường",
       "thông báo bằng văn bản cho bên còn lại", "nghiệm thu khối lượng hoàn thành", "bố trí nhân lực chuyên môn",
       "mua bảo hiểm công trình", "kiểm tra chất lượng vật liệu đầu vào", "khắc phục sai sót trong thời gian bảo hành",
       "lập biên bản xác nhận khối lượng", "báo cáo tiến độ thi công hằng tuần", "hoàn trả tạm ứng còn lại"]
COND = ["theo quy định tại phụ lục kèm theo hợp đồng", "phù hợp với tiêu chuẩn kỹ thuật đã được phê duyệt",
        "trong trường hợp bất khả kháng thì được gia hạn tương ứng", "căn cứ biên bản nghiệm thu từng giai đoạn",
        "sau khi có xác nhận của đại diện hợp pháp của hai bên", "không làm ảnh hưởng đến tiến độ chung của dự án"]
TITLES = ["Đối tượng hợp đồng", "Giá hợp đồng và thanh toán", "Tiến độ thực hiện", "Chất lượng và nghiệm thu",
          "Bảo hành công trình", "Trách nhiệm của các bên", "Bảo hiểm và rủi ro", "Phạt vi phạm và bồi thường",
          "Điều chỉnh hợp đồng", "Tạm ngừng và chấm dứt", "Giải quyết tranh chấp", "An toàn lao động", "Bất khả kháng"]
ATITLES = ["Bảng khối lượng và đơn giá", "Tiến độ chi tiết", "Danh mục vật tư thiết bị", "Biểu giá điều chỉnh",
           "Yêu cầu kỹ thuật", "Mẫu biên bản nghiệm thu", "Danh mục hồ sơ hoàn công", "Bảo lãnh và bảo hiểm"]
ITEMS = ["Bê tông thương phẩm", "Thép cây", "Cát vàng", "Đá dăm", "Ống HDPE", "Máy bơm ly tâm", "Van một chiều", "Cáp điện",
         "Tủ phân phối", "Gạch xây", "Xi măng", "Sơn chống thấm", "Quạt hướng trục", "Khớp nối mềm", "Cọc khoan nhồi"]
UNITS = ["m3", "tấn", "m2", "cái", "bộ", "m", "kg", "md"]
HEADER = ["STT", "Hạng mục", "ĐVT", "Khối lượng", "Đơn giá", "Thành tiền", "Ghi chú"]
NEG_PAIRS = [("phải", "không phải"), ("được quyền", "không được quyền"), ("có trách nhiệm", "không có trách nhiệm"),
             ("cam kết", "không cam kết"), ("đồng ý", "không đồng ý"), ("được phép", "không được phép"),
             ("chịu trách nhiệm", "không chịu trách nhiệm")]
BOILER = []  # filled deterministically in build


def money(v):
    return f"{v:,}".replace(",", ".")


def make_clause(rng, cid):
    subj, verb = rng.choice(SUBJ), rng.choice(VERB)
    s = f"{subj} {verb} {rng.choice(ACT)} {rng.choice(COND)}"
    nums = []
    r = rng.random()
    if r < 0.30:
        v = money(rng.randrange(10, 9999) * 1_000_000 + rng.randrange(1, 999) * 1000)
        s += f", với giá trị {v} đồng"; nums.append(("price", v))
    elif r < 0.50:
        v = str(rng.randrange(2, 99) * 5 + rng.randrange(0, 5)); s += f", tỷ lệ {v}%"; nums.append(("percent", v + "%"))
    elif r < 0.68:
        v = f"{rng.randrange(1, 28):02d}/{rng.randrange(1, 13):02d}/{rng.randrange(2026, 2030)}"
        s += f", chậm nhất ngày {v}"; nums.append(("date", v))
    elif r < 0.85:
        v = str(rng.randrange(3, 365)); s += f", trong thời hạn {v} ngày"; nums.append(("days", v))
    else:
        v = str(rng.randrange(2, 900)); s += f", khối lượng {v} {rng.choice(UNITS)}"; nums.append(("qty", v))
    return {"t": "clause", "id": cid, "text": s + ".", "nums": nums, "lead": f"{subj} {verb}", "verb": verb, "boiler": False}


def note_text(rng):
    k = rng.randrange(4)
    if k == 0: return f"Đã bao gồm thuế VAT {rng.choice([5, 8, 10])}%"
    if k == 1: return f"Giao hàng trước ngày {rng.randrange(1, 28):02d}/{rng.randrange(1, 13):02d}/{rng.randrange(2026, 2030)}"
    if k == 2: return "Bao gồm chi phí vận chuyển đến công trình"
    return f"Bảo hành {rng.choice([12, 18, 24, 36, 48, 60])} tháng"


def make_table(rng, tid, annex=False):
    nrows = rng.randrange(5, 13)
    rows, seen = [], set()
    for i in range(nrows):
        while True:
            name = f"{rng.choice(ITEMS)} loại {chr(65 + rng.randrange(8))}{rng.randrange(10, 99)}"
            if name not in seen: seen.add(name); break
        q = rng.randrange(2, 900); p = rng.randrange(5, 900) * 10_000
        rows.append({"key": f"T{tid}R{i}", "cells": [str(i + 1), name, rng.choice(UNITS), str(q), money(p), money(p * q), note_text(rng)]})
    return {"t": "table", "id": tid, "caption": f"Bảng {tid}. Bảng khối lượng và đơn giá hạng mục số {tid}", "rows": rows}


def build_model(pages, nclauses, seed=SEED):
    rng = random.Random(seed * 1000 + pages)
    boiler = []
    for j in range(40):
        c = make_clause(rng, "B"); c["boiler"] = True; boiler.append(c)
    ntab = min(200, max(6, int(pages * 0.4)))
    n_annex = min(12, max(2, pages // 25))
    ann_clauses = max(6, int(nclauses * 0.15)); main_clauses = nclauses - ann_clauses
    main_tables = int(ntab * 0.7); ann_tables = ntab - main_tables
    tid = [0]

    def clause_for(cid):
        r = rng.random()
        if r < 0.12:                       # verbatim boilerplate (identical text in many places)
            b = copy.deepcopy(rng.choice(boiler)); b["id"] = cid; return b
        if r < 0.22:                       # near duplicate: boilerplate with one numeric value changed
            b = copy.deepcopy(rng.choice(boiler)); b["id"] = cid
            nl = "Bên thứ ba " + b["verb"]
            b["text"] = b["text"].replace(b["lead"], nl, 1); b["lead"] = nl
            b["boiler"] = True; b["nums"] = []; return b
        return make_clause(rng, cid)

    arts, made, a = [], 0, 0
    every = max(1, main_clauses // max(1, main_tables))
    while made < main_clauses:
        a += 1
        art = {"kind": "art", "no": a, "title": f"{rng.choice(TITLES)} ({a})", "blocks": []}
        for k in range(1, rng.randrange(5, 10)):
            art["blocks"].append(clause_for(f"{a}.{k}")); made += 1
            if made % every == 0 and tid[0] < main_tables:
                tid[0] += 1; art["blocks"].append(make_table(rng, tid[0]))
        arts.append(art)
    annexes, made2 = [], 0
    ev2 = max(1, ann_clauses // max(1, ann_tables))
    for n in range(1, n_annex + 1):
        an = {"kind": "annex", "no": n, "title": f"{rng.choice(ATITLES)} ({n})", "blocks": []}
        per = max(2, ann_clauses // n_annex)
        for k in range(1, per + 1):
            an["blocks"].append(clause_for(f"PL{n}-{k}")); made2 += 1
            if made2 % ev2 == 0 and tid[0] < ntab:
                tid[0] += 1; an["blocks"].append(make_table(rng, tid[0]))
        annexes.append(an)
    while tid[0] < ntab:  # leftover tables
        tid[0] += 1; annexes[tid[0] % n_annex]["blocks"].append(make_table(rng, tid[0]))
    return {"articles": arts, "annexes": annexes}


# ---------------- rendering ----------------
def table_el(tb):
    t = ET.Element("table", {"class": "ruled", "data-table": str(tb["id"])})
    cg = ET.SubElement(t, "colgroup")
    for w in (5, 26, 7, 12, 15, 18, 17):
        ET.SubElement(cg, "col", {"style": f"width:{w}%"})
    tr = ET.SubElement(ET.SubElement(t, "thead"), "tr")
    for h in HEADER:
        ET.SubElement(tr, "th").text = h
    tbody = ET.SubElement(t, "tbody")
    for r in tb["rows"]:
        tr = ET.SubElement(tbody, "tr", {"data-row": r["key"]})
        for c in r["cells"]:
            ET.SubElement(tr, "td").text = c
    return t


def flatten(model):
    for art in model["articles"]:
        yield ("h2", f"Điều {art['no']}. {art['title']}", None)
        for b in art["blocks"]:
            yield from _blk(b)
    for an in model["annexes"]:
        yield ("h2", f"PHỤ LỤC {an['no']}. {an['title']}", None)
        for b in an["blocks"]:
            yield from _blk(b)


def _blk(b):
    if b["t"] == "clause":
        yield ("p", f"{b['id']}. {b['text']}", None)
    else:
        yield ("p", b["caption"], None)
        yield ("table", None, table_el(b))


def _hf(ctx, page, total):
    for y, txt in ((10, "HỢP ĐỒNG THI CÔNG XÂY DỰNG SỐ 118/2026/HĐ-XD - DỰ ÁN KHU ĐÔ THỊ MẪU - BẢN THƯƠNG THẢO"),
                   (566, f"Tài liệu lưu hành nội bộ - Trang {page} / {total}")):
        lay = rc.text_layout(ctx, txt, rc.RIGHT - rc.LEFT, 8.5)
        ctx.set_source_rgb(.45, .45, .45); ctx.move_to(rc.LEFT, y); PangoCairo.show_layout(ctx, lay)


def render_model(model, path, total=0):
    scratch = cairo.Context(cairo.RecordingSurface(cairo.CONTENT_COLOR_ALPHA, None))
    pages = 0
    with cairo.PDFSurface(str(path), rc.WIDTH, rc.HEIGHT) as pdf:
        pdf.set_metadata(cairo.PDF_METADATA_CREATE_DATE, "2026-12-05T00:00:00Z")
        pdf.set_metadata(cairo.PDF_METADATA_MOD_DATE, "2026-12-05T00:00:00Z")
        ctx = cairo.Context(pdf)
        y, used = 34, False
        _hf(ctx, 1, total)
        for tag, text, el in flatten(model):
            if tag == "table":
                h = rc.draw_table(scratch, el, 0, 0)["box"][3] + 8
            else:
                lay = rc.text_layout(scratch, text, rc.RIGHT - rc.LEFT, 12.75 if tag == "h2" else 10.5,
                                     Pango.Weight.BOLD if tag == "h2" else Pango.Weight.NORMAL)
                h = lay.get_pixel_size()[1] + 8
            if y + h > BOTTOM and used:
                ctx.show_page(); pages += 1; y = 34; used = False; _hf(ctx, pages + 1, total)
            if tag == "table":
                y = rc.draw_table(ctx, el, y, pages + 1)["box"][3] + 8
            else:
                lay = rc.text_layout(ctx, text, rc.RIGHT - rc.LEFT, 12.75 if tag == "h2" else 10.5,
                                     Pango.Weight.BOLD if tag == "h2" else Pango.Weight.NORMAL)
                ctx.set_source_rgb(.09, .14, .20); ctx.move_to(rc.LEFT, y)
                PangoCairo.show_layout(ctx, lay); y += h
            used = True
        ctx.show_page(); pages += 1
    return pages


# ---------------- edits ----------------
def mutate_value(kind, v, rng):
    if kind == "price":
        n = int(v.replace(".", "")); return money(n + rng.choice([-1, 1]) * rng.randrange(1, 90) * 1_000_000 + 7000)
    if kind == "percent":
        n = int(v[:-1]); return f"{n + rng.choice([-3, 2, 5])}%"
    if kind == "date":
        d, m, y = v.split("/"); return f"{(int(d) % 27) + 1:02d}/{m}/{int(y) + 1 if int(y) < 2029 else 2026}"
    if kind in ("days", "qty"):
        n = int(v); return str(n + rng.choice([-1, 1]) * rng.randrange(1, 40) if n > 45 else n + rng.randrange(1, 40))
    raise ValueError(kind)


def apply_edits(model, pages, seed=SEED):
    rng = random.Random(seed * 7 + pages)
    new = copy.deepcopy(model)
    truth = []
    blocks = lambda sec: [(si, bi) for si, s in enumerate(new[sec]) for bi, b in enumerate(s["blocks"])]
    clauses = [(sec, si, bi) for sec in ("articles", "annexes") for si, bi in blocks(sec) if new[sec][si]["blocks"][bi]["t"] == "clause"]
    tables = [(sec, si, bi) for sec in ("articles", "annexes") for si, bi in blocks(sec) if new[sec][si]["blocks"][bi]["t"] == "table"]
    get = lambda c: new[c[0]][c[1]]["blocks"][c[2]]
    n_prose = max(5, pages // 5); n_pneg = max(4, pages // 10); n_combo = max(3, pages // 25)
    n_tnum = max(4, pages // 10); n_tnote = max(3, pages // 20); n_tneg = max(3, pages // 20); n_sim = max(2, pages // 25)
    n_add = max(2, pages // 25); n_del = max(2, pages // 25); n_move = max(2, pages // 50)
    n_radd = max(2, pages // 25); n_rdel = max(2, pages // 25); n_rswap = max(2, pages // 50)
    pool = clauses[:]; rng.shuffle(pool); used = set()

    def take(pred=lambda b: True):
        for c in pool:
            if c not in used and pred(get(c)):
                used.add(c); return c
        raise RuntimeError("pool exhausted")

    # prose numeric
    for _ in range(n_prose):
        b = get(take(lambda b: b["nums"] and not b["boiler"] or (b["nums"] and rng.random() < .3)))
        kind, v = b["nums"][0]; nv = mutate_value(kind, v, rng); assert b["text"].count(v) == 1
        b["text"] = b["text"].replace(v, nv)
        truth.append({"type": "prose_numeric", "kind": kind, "old_value": v, "new_value": nv, "anchor": b["id"]})

    def neg_flip(b):
        for o, n in NEG_PAIRS:
            if b["verb"] == o:
                lead_old = b["lead"]; lead_new = lead_old[: -len(o)] + n
                assert b["text"].startswith(lead_old)
                b["text"] = lead_new + b["text"][len(lead_old):]; b["lead"] = lead_new; b["verb"] = n
                return lead_old, lead_new
        raise RuntimeError

    for _ in range(n_pneg):
        b = get(take(lambda b: b["verb"] in dict(NEG_PAIRS) and b["lead"].split()[0] != "Bên"[:0] + "~"))
        lo, ln = neg_flip(b)
        truth.append({"type": "prose_negation", "old_value": lo, "new_value": ln, "anchor": b["id"]})
    for _ in range(n_combo):   # simultaneous: negation + numeric in the same clause
        b = get(take(lambda b: b["nums"] and b["verb"] in dict(NEG_PAIRS) and not b["boiler"]))
        kind, v = b["nums"][0]; nv = mutate_value(kind, v, rng)
        lo, ln = neg_flip(b)
        assert b["text"].count(v) == 1
        b["text"] = b["text"].replace(v, nv)
        truth.append({"type": "prose_numeric", "kind": kind, "old_value": v, "new_value": nv, "anchor": b["id"], "simultaneous": True})
        truth.append({"type": "prose_negation", "old_value": lo, "new_value": ln, "anchor": b["id"], "simultaneous": True})
    # tables
    tpool = tables[:]; rng.shuffle(tpool)

    def free_row(tb, pred=lambda r: True):
        c = [r for r in tb["rows"] if not r.get("touched") and pred(r)]
        if not c: return None
        r = rng.choice(c); r["touched"] = True; return r

    def tcell(tbk, r, col, nv, kind):
        old = r["cells"][col]; r["cells"][col] = nv
        truth.append({"type": "table_numeric", "kind": kind, "old_value": old, "new_value": nv, "anchor": r["key"], "item": r["cells"][1],
                      "table": tbk["id"]})

    ti = 0
    def nexttb():
        nonlocal ti
        c = tpool[ti % len(tpool)]; ti += 1; return new[c[0]][c[1]]["blocks"][c[2]]

    done = 0
    while done < n_tnum:
        tb = nexttb(); r = free_row(tb)
        if not r: continue
        col = rng.choice([3, 4])
        old = r["cells"][col]
        nv = str(int(old) + rng.randrange(1, 50)) if col == 3 else money(int(old.replace(".", "")) + rng.randrange(1, 90) * 10_000)
        tcell(tb, r, col, nv, "qty" if col == 3 else "price"); done += 1
    done = 0
    while done < n_tnote:
        tb = nexttb(); r = free_row(tb, lambda r: r["cells"][6].startswith(("Đã bao gồm thuế", "Giao hàng", "Bảo hành")))
        if not r: continue
        old = r["cells"][6]
        if old.startswith("Đã bao gồm"):
            v = old.split("VAT ")[1]; nv = old.replace(v, f"{int(v[:-1]) + rng.choice([2, 3, -3])}%"); kind = "percent"
        elif old.startswith("Giao"):
            v = old.rsplit(" ", 1)[1]; nv = old.replace(v, mutate_value("date", v, rng)); kind = "date"
        else:
            n = int(old.split()[2]); nv = f"Bảo hành {n + 12} tháng"; kind = "months"
        tcell(tb, r, 6, nv, "note_" + kind); done += 1
    done = 0
    while done < n_tneg:
        tb = nexttb(); r = free_row(tb, lambda r: r["cells"][6].startswith(("Đã bao gồm", "Bao gồm")))
        if not r: continue
        old = r["cells"][6]
        nv = "Không bao gồm" + old[len("Bao gồm"):] if old.startswith("Bao gồm") else "Chưa bao gồm" + old[len("Đã bao gồm"):]
        tcell(tb, r, 6, nv, "note_negation"); done += 1
    done = 0
    while done < n_sim:        # simultaneous: qty + price + note in one row
        tb = nexttb(); r = free_row(tb, lambda r: r["cells"][6].startswith(("Đã bao gồm", "Bao gồm")))
        if not r: continue
        q = r["cells"][3]; p = r["cells"][4]
        tcell(tb, r, 3, str(int(q) + 17), "qty"); tcell(tb, r, 4, money(int(p.replace(".", "")) + 330_000), "price")
        old = r["cells"][6]
        tcell(tb, r, 6, "Không bao gồm" + old[len("Bao gồm"):] if old.startswith("Bao gồm") else "Chưa bao gồm" + old[len("Đã bao gồm"):], "note_negation")
        for t in truth[-3:]: t["simultaneous"] = True
        done += 1
    # structural clause edits
    victims_del = [take() for _ in range(n_del)]
    victims_move = [take(lambda b: not b["boiler"]) for _ in range(n_move)]
    adds = []
    for k in range(n_add):
        sec = "articles"; si = rng.randrange(len(new[sec]))
        c = {"t": "clause", "id": f"{new[sec][si]['no']}.99", "boiler": False, "nums": [],
             "text": f"Bên B cam kết bổ sung điều khoản phát sinh số {k + 1} với giá trị {money(777_000_000 + k * 1111)} đồng."}
        adds.append((sec, si, c))
    for c in victims_move:
        truth.append({"type": "clause_moved", "old_value": get(c)["text"], "new_value": get(c)["text"], "anchor": get(c)["id"]})
    for c in victims_del:
        truth.append({"type": "clause_deleted", "old_value": get(c)["text"], "new_value": None, "anchor": get(c)["id"]})
    for sec, si, c in adds:
        truth.append({"type": "clause_added", "old_value": None, "new_value": c["text"], "anchor": c["id"]})
    # table row ops
    for i in range(n_radd):
        tb = nexttb()
        row = {"key": f"T{tb['id']}RN{i}", "cells": [str(len(tb["rows"]) + 1), f"Hạng mục bổ sung số {tb['id']}-{i + 1}", "bộ", str(11 + i), "12.340.000", money(12_340_000 * (11 + i)), "Bổ sung theo phụ lục"]}
        tb["rows"].append(row)
        truth.append({"type": "row_added", "old_value": None, "new_value": row["cells"][1], "anchor": row["key"], "table": tb["id"]})
    for i in range(n_rdel):
        for _ in range(50):
            tb = nexttb(); r = free_row(tb, lambda r: "RN" not in r["key"])
            if r and len(tb["rows"]) > 4: break
        tb["rows"].remove(r)
        truth.append({"type": "row_deleted", "old_value": r["cells"][1], "new_value": None, "anchor": r["key"], "table": tb["id"]})
    for i in range(n_rswap):
        for _ in range(200):
            tb = nexttb()
            idx = [j for j, r in enumerate(tb["rows"]) if not r.get("touched") and "RN" not in r["key"]]
            pairs = [(a, b) for a, b in zip(idx, idx[1:]) if b == a + 1]
            if pairs: break
        else:
            continue
        a, b = pairs[0]
        tb["rows"][a]["touched"] = tb["rows"][b]["touched"] = True
        tb["rows"][a], tb["rows"][b] = tb["rows"][b], tb["rows"][a]
        truth.append({"type": "row_reordered", "old_value": tb["rows"][b]["cells"][1], "new_value": tb["rows"][a]["cells"][1], "anchor": tb["rows"][a]["key"], "table": tb["id"]})
    # apply structural edits: deletions, moves (renumbered into a distant article), adds
    for sec, si, bi in sorted(victims_del, key=lambda x: (x[0], x[1], -x[2])):
        del new[sec][si]["blocks"][bi]
    movers = [(c, get(c)) for c in victims_move]
    for (sec, si, bi), b in sorted(movers, key=lambda x: (x[0][0], x[0][1], -x[0][2])):
        new[sec][si]["blocks"].remove(b)
        dst = (si + len(new["articles"]) // 2) % len(new["articles"]) if sec == "articles" else (si * 7 + 3) % len(new["articles"])
        b["id"] = f"{new['articles'][dst]['no']}.97"
        new["articles"][dst]["blocks"].append(b)
        for t in truth:
            if t["type"] == "clause_moved" and t["old_value"] == b["text"]:
                t["moved_to_article"] = new["articles"][dst]["no"]
    for sec, si, c in adds:
        new[sec][si]["blocks"].append(c)
    # annex move: first annex goes to the end, and a middle annex goes to the front
    orig = new["annexes"]
    first = orig[0]; mid = orig[len(orig) // 2]
    new["annexes"] = [mid] + [x for x in orig if x is not first and x is not mid] + [first]
    moved = [first["no"], mid["no"]]
    for n in moved:
        src = next(a for a in model["annexes"] if a["no"] == n)
        truth.append({"type": "annex_moved", "anchor": f"PHU LUC {n}", "annex": n,
                      "clause_texts": [b["text"] for b in src["blocks"] if b["t"] == "clause"],
                      "old_value": src["title"], "new_value": src["title"]})
    return new, truth


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def gen_synth(sizes):
    out = {}
    for p in sizes:
        ncl = int(p * 14)
        for _ in range(5):
            model = build_model(p, ncl)
            n = render_model(model, DATA / "_probe.pdf")
            if 0 <= p - n <= max(1, int(p * 0.02)):   # old doc must not exceed the target (production page cap is 100)
                break
            ncl = max(30, int(ncl * p / n))
        old_pdf, new_pdf = DATA / f"synth_{p}_old.pdf", DATA / f"synth_{p}_new.pdf"
        n_old = render_model(model, old_pdf, 0); n_old = render_model(model, old_pdf, n_old)
        newm, truth = apply_edits(model, p)
        n_new = render_model(newm, new_pdf, 0); n_new = render_model(newm, new_pdf, n_new)
        cnt = lambda m, t: sum(1 for sec in ("articles", "annexes") for s in m[sec] for b in s["blocks"] if b["t"] == t)
        gt = {"pages_old": n_old, "pages_new": n_new, "truth": truth, "tables_old": cnt(model, "table"), "clauses_old": cnt(model, "clause"),
              "annexes": len(model["annexes"]), "boilerplate_clauses": sum(1 for sec in ("articles", "annexes") for s in model[sec] for b in s["blocks"] if b["t"] == "clause" and b["boiler"]),
              "truth_counts": {k: sum(1 for t in truth if t["type"] == k) for k in sorted({t["type"] for t in truth})}}
        (DATA / f"synth_{p}_truth.json").write_text(json.dumps(gt, ensure_ascii=False, indent=1), encoding="utf-8")
        out[f"synth_{p}"] = {"old": old_pdf.name, "new": new_pdf.name, "truth": f"synth_{p}_truth.json",
                             **{k: gt[k] for k in ("pages_old", "pages_new", "tables_old", "clauses_old", "annexes", "truth_counts")}}
        print(p, n_old, n_new, gt["tables_old"], gt["clauses_old"], gt["truth_counts"], flush=True)
    (DATA / "_probe.pdf").unlink(missing_ok=True)
    return out


# ---------------- real PDFs (page-level truth only) ----------------
def gen_real(sizes):
    import pypdfium2 as pdfium
    srcs = []
    for d in ("real_contracts", "real_contracts_h3", "real_contracts_h4"):   # NEVER real_contracts_h5
        srcs += sorted((BLITZ / d).glob("*.pdf"))
    docs = [pdfium.PdfDocument(str(p)) for p in srcs]
    out = {}
    for p in sizes:
        blocks = [[(d, i) for i in range(len(d))] for d in docs]
        chosen, pos = [], [0] * len(blocks)
        while len(chosen) < p:
            moved = False
            for bi, b in enumerate(blocks):
                take = b[pos[bi]:pos[bi] + 12]; pos[bi] += len(take); chosen += take; moved |= bool(take)
                if len(chosen) >= p: break
            if not moved: raise SystemExit("pool too small")
        chosen = chosen[:p]
        old = pdfium.PdfDocument.new()
        for d, i in chosen: old.import_pages(d, [i], index=len(old))
        old_pdf = DATA / f"real_{p}_old.pdf"; old.save(str(old_pdf))
        rng = random.Random(SEED + p)
        n_del = max(2, p // 25); n_swap = max(1, p // 50); n_dup = max(2, p // 50)
        cand = rng.sample(range(2, p - 3, 4), n_del + n_swap + n_dup)
        dels = sorted(cand[:n_del]); swaps = [(c, c + 1) for c in cand[n_del:n_del + n_swap]]; dups = sorted(cand[n_del + n_swap:])
        order = list(range(p))
        for a, b in swaps: order[a], order[b] = order[b], order[a]
        seq = []
        for o in order:
            if o in dels: continue
            seq.append(o)
            if o in dups: seq.append(o)   # page duplicated right after itself
        new = pdfium.PdfDocument.new()
        for o in seq:
            d, i = chosen[o]; new.import_pages(d, [i], index=len(new))
        new_pdf = DATA / f"real_{p}_new.pdf"; new.save(str(new_pdf))
        gt = {"pages_old": p, "pages_new": len(seq), "deleted_old_pages_0based": dels, "swapped_old_pages_0based": swaps, "duplicated_old_pages_0based": dups,
              "sources": sorted({srcs[[id(x) for x in docs].index(id(d))].name for d, _ in chosen})}
        (DATA / f"real_{p}_truth.json").write_text(json.dumps(gt, indent=1))
        out[f"real_{p}"] = {"old": old_pdf.name, "new": new_pdf.name, "truth": f"real_{p}_truth.json", "pages_old": p, "pages_new": len(seq)}
        print("real", p, len(seq), flush=True)
    return out


if __name__ == "__main__":
    DATA.mkdir(parents=True, exist_ok=True)
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    mp = DATA / "MANIFEST.json"
    manifest = json.loads(mp.read_text()) if mp.exists() else {}
    if which in ("synth", "all"):
        sizes = tuple(int(x) for x in sys.argv[2].split(",")) if len(sys.argv) > 2 else SYN_SIZES
        manifest.update(gen_synth(sizes))
    if which in ("real", "all"):
        sizes = tuple(int(x) for x in sys.argv[2].split(",")) if len(sys.argv) > 2 else REAL_SIZES
        manifest.update(gen_real(sizes))
    for k, v in manifest.items():
        v["sha256"] = {side: sha(DATA / v[side]) for side in ("old", "new")}
    mp.write_text(json.dumps(manifest, indent=1))
