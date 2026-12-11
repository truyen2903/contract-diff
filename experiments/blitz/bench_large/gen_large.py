#!/usr/bin/env python3
"""Deterministic large-document generator for the ContractDiff large-doc benchmark.

Synthetic: clause-heavy Vietnamese contracts (Dieu N + N.k clauses + tables), rendered with the
existing cairo/Pango renderer helpers (experiments/blitz/render_cairo.py). NEW = OLD plus injected
edits; ground truth is recorded from the edit operations BEFORE any engine run.
Real: concatenation/truncation of public PDFs (pypdfium2.import_pages), NEW = OLD with page-level edits.
"""
import hashlib, json, random, sys, xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLITZ = HERE.parent
sys.path.insert(0, str(BLITZ))
import render_cairo as rc  # noqa: E402  (also appends dist-packages for cairo/gi)
import cairo  # noqa: E402
from gi.repository import Pango, PangoCairo  # noqa: E402

DATA = HERE / "data"
SIZES = (50, 100, 200, 500)
SEED = 20261204
BOTTOM = 540

SUBJ = ["Bên A", "Bên B", "Nhà thầu", "Chủ đầu tư", "Tư vấn giám sát", "Đơn vị thi công", "Nhà cung cấp", "Bên giao thầu"]
VERB = ["có trách nhiệm", "phải", "cam kết", "được quyền", "không được", "đồng ý", "chịu trách nhiệm"]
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
ITEMS = ["Bê tông thương phẩm", "Thép cây", "Cát vàng", "Đá dăm", "Ống HDPE", "Máy bơm ly tâm", "Van một chiều", "Cáp điện",
         "Tủ phân phối", "Gạch xây", "Xi măng", "Sơn chống thấm", "Quạt hướng trục", "Khớp nối mềm", "Cọc khoan nhồi"]
UNITS = ["m3", "tấn", "m2", "cái", "bộ", "m", "kg", "md"]
MONTHS = list(range(1, 13))


def money(v):
    return f"{v:,}".replace(",", ".")


def make_clause(rng, art, k):
    """Return (text, numerics) where numerics = list of (kind, value_string)."""
    s = f"{rng.choice(SUBJ)} {rng.choice(VERB)} {rng.choice(ACT)} {rng.choice(COND)}"
    nums = []
    r = rng.random()
    if r < 0.30:
        v = money(rng.randrange(10, 9999) * 1_000_000 + rng.randrange(1, 999) * 1000)
        s += f", với giá trị {v} đồng"; nums.append(("price", v))
    elif r < 0.50:
        v = str(rng.randrange(2, 99) * 5 + rng.randrange(0, 5)); s += f", tỷ lệ {v}%"; nums.append(("percent", v + "%"))
    elif r < 0.68:
        v = f"{rng.randrange(1, 28):02d}/{rng.choice(MONTHS):02d}/{rng.randrange(2026, 2030)}"
        s += f", chậm nhất ngày {v}"; nums.append(("date", v))
    elif r < 0.85:
        v = str(rng.randrange(3, 365)); s += f", trong thời hạn {v} ngày"; nums.append(("days", v))
    else:
        v = str(rng.randrange(2, 900)); s += f", khối lượng {v} {rng.choice(UNITS)}"; nums.append(("qty", v))
    return {"id": f"{art}.{k}", "text": s + f" (mục {art}.{k})."[:0] + ".", "nums": nums}


def make_table(rng, tid):
    nrows = rng.randrange(5, 13)
    rows = []
    for i in range(nrows):
        q = rng.randrange(2, 900); p = rng.randrange(5, 900) * 10_000
        rows.append({"key": f"T{tid}R{i}", "cells": [str(i + 1), f"{rng.choice(ITEMS)} loại {chr(65 + rng.randrange(8))}{rng.randrange(10, 99)}",
                     rng.choice(UNITS), str(q), money(p), money(p * q)]})
    return {"id": tid, "caption": f"Bảng {tid}. Bảng khối lượng và đơn giá hạng mục số {tid}",
            "header": ["STT", "Hạng mục", "ĐVT", "Khối lượng", "Đơn giá", "Thành tiền"], "rows": rows}


def build_model(pages, seed=SEED):
    """Content volume is calibrated: ~7 clauses + 0.2 tables per page."""
    rng = random.Random(seed * 1000 + pages)
    arts, tid = [], 0
    n_clauses = int(pages * 7.5)
    n_tables = max(20, int(pages * 0.2))
    table_every = max(1, n_clauses // n_tables)
    made = 0
    a = 0
    while made < n_clauses:
        a += 1
        art = {"no": a, "title": f"{rng.choice(TITLES)} ({a})", "blocks": []}
        for k in range(1, rng.randrange(5, 10)):
            art["blocks"].append({"t": "clause", **make_clause(rng, a, k)}); made += 1
            if made % table_every == 0 and tid < 200:
                tid += 1; art["blocks"].append({"t": "table", **make_table(rng, tid)})
        arts.append(art)
    return {"articles": arts}


# ---------------- rendering ----------------
def table_el(tb):
    t = ET.Element("table", {"class": "ruled", "data-table": str(tb["id"])})
    cg = ET.SubElement(t, "colgroup")
    for w in (6, 34, 8, 14, 18, 20):
        ET.SubElement(cg, "col", {"style": f"width:{w}%"})
    th = ET.SubElement(t, "thead"); tr = ET.SubElement(th, "tr")
    for h in tb["header"]:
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
            if b["t"] == "clause":
                yield ("p", f"{b['id']}. {b['text']}", None)
            else:
                yield ("p", b["caption"], None)
                yield ("table", None, table_el(b))


def render_model(model, path):
    scratch = cairo.Context(cairo.RecordingSurface(cairo.CONTENT_COLOR_ALPHA, None))
    pages = 0
    with cairo.PDFSurface(str(path), rc.WIDTH, rc.HEIGHT) as pdf:
        pdf.set_metadata(cairo.PDF_METADATA_CREATE_DATE, "2026-12-04T00:00:00Z")
        pdf.set_metadata(cairo.PDF_METADATA_MOD_DATE, "2026-12-04T00:00:00Z")
        ctx = cairo.Context(pdf)
        y = 30
        used = False
        for tag, text, el in flatten(model):
            if tag == "table":
                h = rc.draw_table(scratch, el, 0, 0)["box"][3] + 8
            else:
                size = 12.75 if tag == "h2" else 10.5
                lay = rc.text_layout(scratch, text, rc.RIGHT - rc.LEFT, size,
                                     Pango.Weight.BOLD if tag == "h2" else Pango.Weight.NORMAL)
                h = lay.get_pixel_size()[1] + 8
            if y + h > BOTTOM and used:
                ctx.show_page(); pages += 1; y = 30; used = False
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
def swap_num(text, old, new):
    assert text.count(old) == 1, (text, old)
    return text.replace(old, new)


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
    import copy
    rng = random.Random(seed * 7 + pages)
    new = copy.deepcopy(model)
    truth = []
    clauses = [(ai, bi) for ai, a in enumerate(new["articles"]) for bi, b in enumerate(a["blocks"]) if b["t"] == "clause"]
    tables = [(ai, bi) for ai, a in enumerate(new["articles"]) for bi, b in enumerate(a["blocks"]) if b["t"] == "table"]
    n_prose = max(5, pages // 5); n_tnum = max(3, pages // 10)
    n_add = max(2, pages // 25); n_del = max(2, pages // 25); n_move = max(2, pages // 50)
    n_radd = max(2, pages // 25); n_rdel = max(2, pages // 25); n_rswap = max(2, pages // 50)
    # pick distinct, non-adjacent victims; structural edits use different clauses than numeric edits
    pool = clauses[:]; rng.shuffle(pool)
    used = set()

    def take(pred=lambda c: True):
        for c in pool:
            if c not in used and pred(c):
                used.add(c); return c
        raise RuntimeError("pool exhausted")

    for _ in range(n_prose):
        ai, bi = take(lambda c: new["articles"][c[0]]["blocks"][c[1]]["nums"])
        b = new["articles"][ai]["blocks"][bi]
        kind, v = b["nums"][0]; nv = mutate_value(kind, v, rng)
        b["text"] = swap_num(b["text"], v, nv)
        truth.append({"type": "prose_numeric", "kind": kind, "old_value": v, "new_value": nv, "anchor": b["id"]})
    tpool = tables[:]; rng.shuffle(tpool)
    tused = set()
    for i in range(n_tnum):
        ai, bi = tpool[i % len(tpool)]
        tb = new["articles"][ai]["blocks"][bi]
        r = rng.choice([r for r in tb["rows"] if not r.get("touched")]); r["touched"] = True
        col = rng.choice([3, 4]); old = r["cells"][col]
        nv = str(int(old) + rng.randrange(1, 50)) if col == 3 else money(int(old.replace(".", "")) + rng.randrange(1, 90) * 10_000)
        r["cells"][col] = nv
        truth.append({"type": "table_numeric", "kind": ["", "", "", "qty", "price"][col], "old_value": old, "new_value": nv,
                      "anchor": r["key"]})
    # clause deletions / moves / additions (text removed or added as whole paragraphs)
    victims_del = [take() for _ in range(n_del)]
    victims_move = [take() for _ in range(n_move)]
    adds = []
    for k in range(n_add):
        ai = rng.randrange(len(new["articles"]))
        c = make_clause(rng, 900 + k, 1); c["id"] = f"{new['articles'][ai]['no']}.99"; c["text"] = (
            f"Bên B cam kết bổ sung điều khoản phát sinh số {k + 1} với giá trị {money(777_000_000 + k * 1111)} đồng.")
        c["t"] = "clause"; adds.append((ai, c))
    movers = []
    for ai, bi in victims_move:
        movers.append((ai, bi, new["articles"][ai]["blocks"][bi]))
    for ai, bi, b in movers:
        truth.append({"type": "clause_moved", "old_value": b["text"], "new_value": b["text"], "anchor": b["id"]})
    for ai, bi in victims_del:
        truth.append({"type": "clause_deleted", "old_value": new["articles"][ai]["blocks"][bi]["text"], "new_value": None,
                      "anchor": new["articles"][ai]["blocks"][bi]["id"]})
    for ai, c in adds:
        truth.append({"type": "clause_added", "old_value": None, "new_value": c["text"], "anchor": c["id"]})
    # table row ops
    for i in range(n_radd):
        ai, bi = tpool[(i * 3 + 1) % len(tpool)]; tb = new["articles"][ai]["blocks"][bi]
        row = {"key": f"T{tb['id']}RN{i}", "cells": [str(len(tb["rows"]) + 1), f"Hạng mục bổ sung số {i + 1}", "bộ", str(11 + i), "12.340.000", money(12_340_000 * (11 + i))]}
        tb["rows"].append(row)
        truth.append({"type": "row_added", "old_value": None, "new_value": row["cells"][1], "anchor": row["key"]})
    for i in range(n_rdel):
        ai, bi = tpool[(i * 5 + 2) % len(tpool)]; tb = new["articles"][ai]["blocks"][bi]
        cand = [r for r in tb["rows"] if not r.get("touched") and not r["key"].startswith("T") or (not r.get("touched") and "RN" not in r["key"])]
        r = cand[-1]; tb["rows"].remove(r)
        truth.append({"type": "row_deleted", "old_value": r["cells"][1], "new_value": None, "anchor": r["key"]})
    for i in range(n_rswap):
        ai, bi = tpool[(i * 7 + 3) % len(tpool)]; tb = new["articles"][ai]["blocks"][bi]
        idx = [j for j, r in enumerate(tb["rows"]) if not r.get("touched") and "RN" not in r["key"]]
        pairs = [(a, b) for a, b in zip(idx, idx[1:]) if b == a + 1]
        if not pairs:
            continue
        a, b = pairs[0]
        tb["rows"][a], tb["rows"][b] = tb["rows"][b], tb["rows"][a]
        truth.append({"type": "row_reordered", "old_value": tb["rows"][b]["cells"][1], "new_value": tb["rows"][a]["cells"][1], "anchor": tb["rows"][a]["key"]})
    # apply structural clause edits (descending index per article to keep indices valid)
    for ai, bi in sorted(victims_del, key=lambda x: (x[0], -x[1])):
        del new["articles"][ai]["blocks"][bi]
    # moves: remove then insert into a distant article
    for ai, bi, b in sorted(movers, key=lambda x: (x[0], -x[1])):
        new["articles"][ai]["blocks"].remove(b)
        dst = (ai + len(new["articles"]) // 2) % len(new["articles"])
        # moved clause is renumbered into the destination article (appended at its end), text unchanged
        b["id"] = f"{new['articles'][dst]['no']}.97"
        new["articles"][dst]["blocks"].append(b)
        for t in truth:
            if t["type"] == "clause_moved" and t["old_value"] == b["text"]:
                t["moved_to_article"] = new["articles"][dst]["no"]
    for ai, c in adds:
        new["articles"][ai]["blocks"].append(c)
    return new, truth


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def count_nodes_hint(model):
    return sum(1 + len(a["blocks"]) for a in model["articles"])


def gen_synth(sizes=SIZES):
    out = {}
    for p in sizes:
        model = build_model(p)
        # calibrate content so rendered pages ~= target
        lo, hi = 0.3, 3.0
        scale = 1.0
        for _ in range(4):
            tmp = DATA / "_probe.pdf"
            n = render_model(model, tmp)
            if abs(n - p) <= max(1, p // 100):
                break
            # rebuild with adjusted volume
            scale *= p / n
            global_scale[0] = scale
            model = build_model(p)
        old_pdf = DATA / f"synth_{p}_old.pdf"; new_pdf = DATA / f"synth_{p}_new.pdf"
        n_old = render_model(model, old_pdf)
        newm, truth = apply_edits(model, p)
        n_new = render_model(newm, new_pdf)
        gt = {"pages_old": n_old, "pages_new": n_new, "truth": truth, "tables_old": sum(1 for a in model["articles"] for b in a["blocks"] if b["t"] == "table"),
              "clauses_old": sum(1 for a in model["articles"] for b in a["blocks"] if b["t"] == "clause")}
        (DATA / f"synth_{p}_truth.json").write_text(json.dumps(gt, ensure_ascii=False, indent=1), encoding="utf-8")
        out[f"synth_{p}"] = {"old": old_pdf.name, "new": new_pdf.name, "truth": f"synth_{p}_truth.json", **{k: gt[k] for k in ("pages_old", "pages_new", "tables_old", "clauses_old")}}
        print(p, n_old, n_new, gt["tables_old"], gt["clauses_old"], len(truth), flush=True)
    (DATA / "_probe.pdf").unlink(missing_ok=True)
    return out


global_scale = [1.0]
_orig_build = build_model


def build_model(pages, seed=SEED):  # noqa: F811  (scale-aware wrapper)
    import types
    rng_pages = int(pages * global_scale[0])
    m = _orig_build(rng_pages, seed)
    return m


# ---------------- real PDFs ----------------
def gen_real(sizes=SIZES):
    import pypdfium2 as pdfium
    src = [BLITZ / "real_contracts_h5" / n for n in (
        "02_bxd_qd1040_mau_hopdong_xaydung.pdf", "03_wwf_vn_hsmt_xaydung_118tr.pdf", "01_undp_tcmt_hsmt_truyenthong_pop.pdf",
        "07_bxd_pl3_mau_hd_tuvan_qlda.pdf", "05_bct_tt18_2020_ppa_mau_dienmattroi.pdf", "06_haiphong_dt_nd_hopdongxaydung_2026.pdf")]
    docs = [pdfium.PdfDocument(str(p)) for p in src]
    seq = [(d, i) for d in docs for i in range(len(d))]
    print("real pool pages", len(seq))
    out = {}
    for p in sizes:
        if p > len(seq):
            print("real: pool too small for", p); continue
        # prefer a mix: interleave sources round-robin by blocks of 25 pages so tables and prose both appear
        blocks = [[(d, i) for i in range(len(d))] for d in docs]
        chosen, pos = [], [0] * len(blocks)
        while len(chosen) < p:
            for bi, b in enumerate(blocks):
                take = b[pos[bi]:pos[bi] + 25]; pos[bi] += len(take); chosen += take
                if len(chosen) >= p: break
        chosen = chosen[:p]
        old = pdfium.PdfDocument.new()
        for d in sorted({id(x[0]) for x in chosen}):
            pass
        # import page by page (grouped runs)
        for d, i in chosen:
            old.import_pages(d, [i], index=len(old))
        old_pdf = DATA / f"real_{p}_old.pdf"; old.save(str(old_pdf))
        # NEW: delete 2 pages, swap 2 pairs of pages (ground truth recorded as page indices of OLD)
        rng = random.Random(SEED + p)
        n_del = max(2, p // 25); n_swap = max(1, p // 50)
        idx = list(range(len(chosen)))
        cand = rng.sample(range(2, len(chosen) - 2, 3), n_del + n_swap)
        dels = sorted(cand[:n_del]); swaps = [(c, c + 1) for c in cand[n_del:]]
        order = idx[:]
        for a, b in swaps:
            order[a], order[b] = order[b], order[a]
        order = [o for o in order if o not in dels]
        new = pdfium.PdfDocument.new()
        for o in order:
            d, i = chosen[o]; new.import_pages(d, [i], index=len(new))
        new_pdf = DATA / f"real_{p}_new.pdf"; new.save(str(new_pdf))
        gt = {"pages_old": p, "pages_new": len(order), "deleted_old_pages_0based": dels, "swapped_old_pages_0based": swaps}
        (DATA / f"real_{p}_truth.json").write_text(json.dumps(gt, indent=1))
        out[f"real_{p}"] = {"old": old_pdf.name, "new": new_pdf.name, "truth": f"real_{p}_truth.json", "pages_old": p, "pages_new": len(order)}
        print("real", p, len(order), flush=True)
    return out


if __name__ == "__main__":
    DATA.mkdir(exist_ok=True)
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    sizes = tuple(int(x) for x in sys.argv[2].split(",")) if len(sys.argv) > 2 else SIZES
    manifest = {}
    mp = DATA / "MANIFEST.json"
    if mp.exists():
        manifest = json.loads(mp.read_text())
    if which in ("synth", "all"):
        manifest.update(gen_synth(sizes))
    if which in ("real", "all"):
        manifest.update(gen_real(sizes))
    for k, v in manifest.items():
        v["sha256"] = {side: sha(DATA / v[side]) for side in ("old", "new")}
    mp.write_text(json.dumps(manifest, indent=1))
