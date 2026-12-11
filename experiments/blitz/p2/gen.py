#!/usr/bin/python3
"""P2 generator: noisy long Vietnamese contract PDFs (cairo/pango) + own ground truth.

Run with /usr/bin/python3 (has cairo/gi). Output: /tmp/.../p2/pairs/NN-name/{old,new}.pdf, truth.json
Doc model: list of blocks:
  ("chuong", "Chương I", "TITLE")
  ("dieu", key, title)                    article, number auto-assigned by order of appearance
  ("kh", text)                            clause "n." auto-numbered within article
  ("pt", text)                            point a) b) auto lettered within clause
  ("p", text)                             free paragraph
  ("table", caption, rows)                rows list of list of str
  ("phuluc", "Phụ lục 1", title)
Text may contain {D:key} -> "Điều N" (current number of article key), {PL:key} annex number.
"""
import json, random, re, sys
from pathlib import Path
sys.path.append("/usr/lib/python3/dist-packages")
import cairo, gi
gi.require_foreign("cairo")
gi.require_version("Pango", "1.0"); gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo

OUT = Path("/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs")
W, H = 595, 842
LM, RM, TM, BM = 60, 535, 70, 780


def layout(ctx, text, width, size, bold=False, italic=False):
    l = PangoCairo.create_layout(ctx)
    f = Pango.FontDescription.from_string("Liberation Sans")
    f.set_absolute_size(size * Pango.SCALE)
    if bold: f.set_weight(Pango.Weight.BOLD)
    if italic: f.set_style(Pango.Style.ITALIC)
    l.set_font_description(f); l.set_width(int(width * Pango.SCALE)); l.set_wrap(Pango.WrapMode.WORD_CHAR)
    l.set_text(text)
    return l


def render(items, path, header="HỢP ĐỒNG CUNG CẤP THIẾT BỊ VÀ DỊCH VỤ số 24/2026/HĐ-KT", fs=10.5, margin=0):
    """items: list of (kind, payload) with kind in h1,h2,p,ind,table. Splits across pages by line."""
    surf = cairo.PDFSurface(str(path), W, H)
    ctx = cairo.Context(surf)
    state = {"page": 1, "y": TM}
    lm, rm = LM + margin, RM - margin

    def furniture():
        ctx.set_source_rgb(.3, .3, .3)
        l = layout(ctx, header, rm - lm, 8); ctx.move_to(lm, 30); PangoCairo.show_layout(ctx, l)
        ctx.set_line_width(.4); ctx.move_to(lm, 48); ctx.line_to(rm, 48); ctx.stroke()
        l = layout(ctx, f"Trang {state['page']}", 60, 8); ctx.move_to(rm - 40, H - 36); PangoCairo.show_layout(ctx, l)
        l = layout(ctx, "Bảo mật - Chỉ lưu hành nội bộ", 200, 8); ctx.move_to(lm, H - 36); PangoCairo.show_layout(ctx, l)
        ctx.set_source_rgb(.05, .08, .12)

    furniture()

    def newpage():
        ctx.show_page(); state["page"] += 1; state["y"] = TM; furniture()

    def put(text, size, indent=0, bold=False, italic=False, gap=5):
        l = layout(ctx, text, rm - lm - indent, size, bold, italic)
        n = l.get_line_count()
        # draw line by line to allow page split
        it = l.get_iter()
        while True:
            line = it.get_line_readonly()
            ink, logical = it.get_line_extents()
            lh = logical.height / Pango.SCALE
            if state["y"] + lh > BM: newpage()
            baseline = it.get_baseline() / Pango.SCALE
            ctx.move_to(lm + indent, state["y"] + baseline - logical.y / Pango.SCALE)
            PangoCairo.show_layout_line(ctx, line)
            state["y"] += lh
            if not it.next_line(): break
        state["y"] += gap

    for kind, payload in items:
        if kind == "h1": put(payload, 13, bold=True, gap=8)
        elif kind == "h2": put(payload, 11.5, bold=True, gap=4)
        elif kind == "p": put(payload, fs)
        elif kind == "ind": put(payload, fs, indent=18)
        elif kind == "ind2": put(payload, fs, indent=36)
        elif kind == "table":
            caption, rows = payload
            if caption: put(caption, fs, italic=True, gap=3)
            ncol = max(len(r) for r in rows)
            colw = [(rm - lm) / ncol] * ncol
            for ri, row in enumerate(rows):
                cells = [layout(ctx, c, colw[i] - 8, 9.5, bold=(ri == 0)) for i, c in enumerate(row)]
                rh = max(c.get_pixel_size()[1] for c in cells) + 6
                if state["y"] + rh > BM: newpage()
                y = state["y"]
                for i, c in enumerate(cells):
                    x = lm + sum(colw[:i])
                    ctx.set_line_width(.5); ctx.rectangle(x, y, colw[i], rh); ctx.stroke()
                    ctx.move_to(x + 4, y + 3); PangoCairo.show_layout(ctx, c)
                state["y"] += rh
            state["y"] += 8
        elif kind == "pagebreak": newpage()
    surf.finish()
    return state["page"]


ROM = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]


def flatten(blocks):
    """Resolve numbering; returns (items, labels) labels: key->number for dieu / phuluc."""
    num = {}; pl = {}
    n = 0; m = 0
    for b in blocks:
        if b[0] == "dieu": n += 1; num[b[1]] = n
        if b[0] == "phuluc": m += 1; pl[b[1]] = m
    def sub(t):
        t = re.sub(r"\{D:(\w+)\}", lambda mo: f"Điều {num[mo.group(1)]}", t)
        t = re.sub(r"\{PL:(\w+)\}", lambda mo: f"Phụ lục {pl[mo.group(1)]}", t)
        return t
    items = []; n = 0; c = 0; p = 0; ch = 0
    idtext = {}
    for b in blocks:
        k = b[0]
        before = len(items)
        if k == "chuong":
            ch += 1; items.append(("h1", f"Chương {ROM[ch-1]}. {b[2]}"))
        elif k == "dieu":
            n += 1; c = 0; items.append(("h2", f"Điều {n}. {sub(b[2])}"))
        elif k == "kh":
            c += 1; p = 0; items.append(("p", f"{c}. {sub(b[1])}"))
        elif k == "pt":
            p += 1; items.append(("ind", f"{'abcdefghij'[p-1]}) {sub(b[1])}"))
        elif k == "p": items.append(("p", sub(b[1])))
        elif k == "table": items.append(("table", (sub(b[1]) if b[1] else "", [[sub(x) for x in r] for r in b[2]])))
        elif k == "phuluc":
            items.append(("pagebreak", None)) if b[3:] and b[3] else None
            items.append(("h1", f"Phụ lục {pl[b[1]]}. {sub(b[2])}"))
        elif k == "pagebreak": items.append(("pagebreak", None))
        if k in ("kh", "pt", "dieu", "p", "table") and len(b) > 2 and isinstance(b[-1], str) and len(items) > before:
            idtext[b[-1]] = items[before][1] if k != "table" else items[before][1]
    flatten.last = idtext
    return items, num, pl


def write_pair(name, old_blocks, new_blocks, truth, **kw):
    d = OUT / name; d.mkdir(parents=True, exist_ok=True)
    pages = {}
    for side, blocks, rk in (("old", old_blocks, kw.get("old_render", {})), ("new", new_blocks, kw.get("new_render", {}))):
        items, num, pl = flatten(blocks)
        pages[side] = render(items, d / f"{side}.pdf", **rk)
        truth.setdefault("idtext", {})[side] = flatten.last
        truth.setdefault("numbering", {})[side] = {"dieu": num, "phuluc": pl}
        (d / f"{side}.txt").write_text("\n".join(f"{k}: {p if isinstance(p, str) else p}" for k, p in items if k != "pagebreak"), encoding="utf-8")
    truth["pages"] = pages
    (d / "truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1), encoding="utf-8")
    return pages
