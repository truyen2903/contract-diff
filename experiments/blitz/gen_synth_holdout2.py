#!/usr/bin/env python3
"""Build synth-holdout2 (pairs 41-48): full Vietnamese contract documents with heavy simultaneous edits.

Independent of any engine. Ground truth is recorded from the edit operations applied to the table
models (gen_pairs.oracle) before any PDF is produced or any engine sees a fixture. Deterministic:
fixed seed, fixed PDF dates, no wall-clock input.

Conventions (decisions recorded up front, the oracle follows them):
* Oracle compares whitespace-normalised, case- and diacritic-sensitive strings per (row key, column key).
* A merged cell stores its value at the anchor; covered cells store "" on that side.
* Cells that are "" on one side and absent (row/column missing) on the other are NOT changes
  (empty added/removed rows/columns carry no value).
* Header cells, captions, prose, headers/footers and clause numbers are layout, not scored.
* Formatting-only: italic/bold + forced re-wrap probes, font/pitch/margin/rule changes, repagination.
"""

import hashlib
import json
import random
import re
import sys
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_pairs import ROOT, SIDES, oracle, schedule  # noqa: E402

if "/usr/lib/python3/dist-packages" not in sys.path:
    sys.path.append("/usr/lib/python3/dist-packages")
import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_foreign("cairo")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

SEED = 20261241
SPLIT = "synth-holdout2"
A4P, A4L = (595.3, 841.9), (841.9, 595.3)
INK = (.09, .11, .16)
NUMBER = re.compile(r"[-(]?\d[\d.,]*\)?%?")


# ------------------------------------------------------------------ text primitives

def new_ctx():
    return cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 10, 10))


def text_layout(ctx, value, width, size, font, bold=False, italic=False):
    layout = PangoCairo.create_layout(ctx)
    desc = Pango.FontDescription.from_string(font)
    desc.set_absolute_size(size * Pango.SCALE)
    desc.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.NORMAL)
    if italic:
        desc.set_style(Pango.Style.ITALIC)
    layout.set_font_description(desc)
    layout.set_width(int(max(width, 4) * Pango.SCALE))
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    layout.set_text(value)
    return layout


def wrap(ctx, text, width, size, font, bold=False, italic=False):
    out = []
    for para in text.split("\n"):
        raw = para.encode()
        lay = text_layout(ctx, para, width, size, font, bold, italic)
        got = [raw[ln.start_index:ln.start_index + ln.length].decode().strip()
               for ln in lay.get_lines_readonly()]
        out.extend(got or [""])
    return out


def line_width(ctx, text, size, font, bold=False, italic=False):
    return text_layout(ctx, text, 5000, size, font, bold, italic).get_pixel_size()[0]


def natural(ctx, size, font):
    return text_layout(ctx, "Ag", 1000, size, font).get_pixel_size()[1]


# ------------------------------------------------------------------ table model + edit log

def money(value):
    return f"{value:,}".replace(",", ".")


def num(text):
    s = text.strip().replace(".", "").replace(",", ".")
    neg = s.startswith("(") or s.startswith("-")
    s = s.strip("()-%")
    return -float(s) if neg else float(s)


def k(i):
    return f"r{i:02d}"


def mk(tid, spec, records, opts=None, hdr=None):
    """spec: [(col, label, width)]; records: list of tuples (row keys r00...)."""
    cols = [c for c, _, _ in spec]
    t = schedule(tid, "", cols, [list(r) for r in records])
    t.update(labels={c: lab for c, lab, _ in spec}, widths={c: w for c, _, w in spec},
             spans={"old": {}, "new": {}}, hdr=hdr or {}, opts=opts or {"old": {}, "new": {}},
             page_rows={"old": set(), "new": set()}, ops=[], format_only=[])
    return t


def setc(t, key, col, value):
    row = t["new"]["rows"][key]
    assert row[col] != value, (t["id"], key, col, value)
    t["ops"].append(f"edit {key}.{col}: {row[col]!r} -> {value!r}")
    row[col] = value


def setm(t, key, **values):
    for col, value in values.items():
        setc(t, key, col, value)


def delrow(t, *keys):
    st = t["new"]
    for key in keys:
        st["order"].remove(key)
        del st["rows"][key]
        st["rows"] = dict(st["rows"])
        t["spans"]["new"] = {a: s for a, s in t["spans"]["new"].items() if a[0] != key}
        t["ops"].append(f"delete row {key}")


def addrow(t, key, values, at):
    st = t["new"]
    assert key not in st["rows"]
    st["rows"][key] = {**dict.fromkeys(st["columns"], ""), **values}
    st["order"].insert(at, key)
    t["ops"].append(f"insert row {key} at {at}: {values}")


def moverow(t, key, at):
    order = t["new"]["order"]
    order.remove(key)
    order.insert(at, key)
    t["ops"].append(f"move row {key} to index {at}")


def neworder(t, keys):
    assert sorted(keys) == sorted(t["new"]["order"])
    t["new"]["order"] = list(keys)
    t["ops"].append(f"row order -> {keys}")


def newcols(t, order, **added):
    st = t["new"]
    order = order.split() if isinstance(order, str) else order
    assert set(order) <= set(st["columns"]) | set(added)
    dropped = [c for c in st["columns"] if c not in order]
    for key, (label, width, default) in added.items():
        t["labels"][key] = label
        t["widths"][key] = width
        for rk, row in st["rows"].items():
            row[key] = default.get(rk, "") if isinstance(default, dict) else default
    st["columns"] = list(order)
    t["spans"]["new"] = {a: s for a, s in t["spans"]["new"].items() if a[1] in order}
    t["ops"].append(f"columns -> {order}; added {sorted(added)}; dropped {dropped}")


def span(t, sides, key, col, w=1, h=1):
    for side in sides if isinstance(sides, (list, tuple)) else [sides]:
        cols = t[side]["columns"]
        keys = t[side]["order"]
        i, r = cols.index(col), keys.index(key)
        for cc in cols[i:i + w]:
            for rr in keys[r:r + h]:
                if (rr, cc) != (key, col):
                    assert t[side]["rows"][rr][cc] == "", (t["id"], side, rr, cc)
        t["spans"][side][(key, col)] = (h, w)
        t["ops"].append(f"{side}: merged {key}.{col} {h}x{w}")


def probe(t, *cells):
    for key, col in cells:
        o = t["old"]["rows"].get(key, {}).get(col)
        n = t["new"]["rows"][key][col]
        assert o == n and n.count(" ") >= 1, (t["id"], key, col, n)
        t["format_only"].append((key, col))
        t["ops"].append(f"formatting-only emphasis {key}.{col}")


def upd(t, key, **values):
    for col, value in values.items():
        if t["new"]["rows"][key][col] != value:
            setc(t, key, col, value)


def reprice(t, key, qty=None, price=None):
    row = t["new"]["rows"][key]
    q = num(qty if qty is not None else row["qty"])
    p = num(price if price is not None else row["price"])
    vals = {}
    if qty is not None:
        vals["qty"] = qty
    if price is not None:
        vals["price"] = price
    vals["amount"] = money(int(round(q * p)))
    setm(t, key, **vals)


def group_header(groups, depth=2):
    def fn(cols, labels):
        cells, i = [], 0
        while i < len(cols):
            g = groups.get(cols[i])
            if g is None:
                cells.append((0, i, depth, 1, labels[cols[i]]))
                i += 1
                continue
            j = i
            while j + 1 < len(cols) and groups.get(cols[j + 1]) == g:
                j += 1
            cells.append((0, i, 1, j - i + 1, g))
            cells.extend((1, kk, depth - 1, 1, labels[cols[kk]]) for kk in range(i, j + 1))
            i = j + 1
        return cells
    return fn


# ------------------------------------------------------------------ document model

class V:
    """Whole-block variant: item for OLD and item for NEW (None = absent)."""
    def __init__(self, old, new):
        self.old, self.new = old, new


INLINE = re.compile(r"<<(.*?)\|(.*?)>>")


def A(key, title, *items):
    return {"key": key, "title": title, "items": list(items)}


def resolve(doc, side):
    """Flatten articles -> blocks for a side. Returns (blocks, numbers by article key)."""
    nums = {key: n for n, key in enumerate(doc["order"][side], 1)}
    idx = 0 if side == "old" else 1

    def sub(text):
        text = INLINE.sub(lambda m: m.group(idx + 1), text)
        return re.sub(r"\{ref:(\w+)\}", lambda m: str(nums[m.group(1)]), text)

    def item_of(it):
        if isinstance(it, V):
            return item_of(it.old if side == "old" else it.new)
        return it

    blocks = []
    for it in doc["pre"]:
        it = item_of(it)
        if it:
            blocks.append((it[0], sub(it[1])) if it[0] != "tbl" else it)
    for key in doc["order"][side]:
        art = doc["arts"][key]
        n, c = nums[key], 0
        blocks.append(("art", sub(f"Điều {n}. {art['title']}")))
        for it in art["items"]:
            it = item_of(it)
            if not it:
                continue
            if it[0] == "tbl":
                blocks.append(it)
            elif it[0] == "c":
                c += 1
                blocks.append(("p", f"{n}.{c}. {sub(it[1])}"))
            elif it[0] == "sig":
                blocks.append(it)
            else:
                blocks.append((it[0], sub(it[1])))
    for it in doc["post"]:
        it = item_of(it)
        if it:
            blocks.append(it)
    return blocks


# ------------------------------------------------------------------ renderer

def table_plan(ctx, t, side, st, X0, X1):
    o = {**st["t"], **t["opts"].get(side, {})}
    state = t[side]
    cols, keys = state["columns"], state["order"]
    total = sum(t["widths"][c] for c in cols)
    bounds, x = {}, X0
    for c in cols:
        w = (X1 - X0) * t["widths"][c] / total
        bounds[c] = [x, x + w]
        x += w
    pad, vpad, size, font = o["pad"], o["vpad"], o["size"], o["font"]
    lh = o["pitch"] * size
    fn = t["hdr"].get(side)
    hcells_raw = fn(cols, t["labels"]) if fn else [(0, i, 1, 1, t["labels"][c]) for i, c in enumerate(cols)]
    hcells = []
    for r, c, h, w, text in hcells_raw:
        x0, x1 = bounds[cols[c]][0], bounds[cols[c + w - 1]][1]
        lines = wrap(ctx, text, x1 - x0 - 2 * pad, size, font, True)
        hcells.append(dict(r=r, c=c, h=h, w=w, x0=x0, x1=x1, lines=lines, th=len(lines) * lh + 2 * vpad))
    nh = max(c["r"] + c["h"] for c in hcells)
    hh = [o["min_h"]] * nh
    for cell in hcells:
        if cell["h"] == 1:
            hh[cell["r"]] = max(hh[cell["r"]], cell["th"])
    for cell in hcells:
        if cell["h"] > 1:
            need = cell["th"] - sum(hh[cell["r"]:cell["r"] + cell["h"]])
            if need > 0:
                hh[cell["r"] + cell["h"] - 1] += need
    probes = set(t["format_only"]) if side == "new" else set()
    spans = t["spans"][side]
    covered, body = set(), []
    for r, key in enumerate(keys):
        for c, col in enumerate(cols):
            if (r, c) in covered:
                continue
            h, w = spans.get((key, col), (1, 1))
            for i in range(r, r + h):
                for j in range(c, c + w):
                    covered.add((i, j))
            value = state["rows"][key][col]
            x0, x1 = bounds[col][0], bounds[cols[c + w - 1]][1]
            emph = (key, col) in probes
            if emph:
                words = value.split()
                mid = len(words) // 2
                value = " ".join(words[:mid]) + "\n" + " ".join(words[mid:])
            bold = emph and o.get("probe") == "bold"
            lines = wrap(ctx, value, x1 - x0 - 2 * pad, size, font, bold, emph and not bold)
            body.append(dict(r=r, c=c, h=h, w=w, x0=x0, x1=x1, lines=lines, emph=emph, bold=bold,
                             value=value, th=len(lines) * lh + 2 * vpad))
    heights = [o["min_h"]] * len(keys)
    for cell in body:
        if cell["h"] == 1:
            heights[cell["r"]] = max(heights[cell["r"]], cell["th"])
    for cell in body:
        if cell["h"] > 1:
            need = cell["th"] - sum(heights[cell["r"]:cell["r"] + cell["h"]])
            if need > 0:
                heights[cell["r"] + cell["h"] - 1] += need
    block_end = list(range(1, len(keys) + 1))
    for cell in body:
        for i in range(cell["r"], cell["r"] + cell["h"]):
            block_end[i] = max(block_end[i], cell["r"] + cell["h"])
    starts, i = [], 0
    while i < len(keys):
        j, kk = block_end[i], i
        while kk < j:
            j = max(j, block_end[kk])
            kk += 1
        starts.append((i, j))
        i = j
    return dict(o=o, cols=cols, keys=keys, bounds=bounds, hcells=hcells, hh=hh, head_h=sum(hh),
                body=body, heights=heights, starts=starts, lh=lh, nat=natural(ctx, size, font))


class Flow:
    def __init__(self, st, tables, side):
        self.st, self.tables, self.side = st, tables, side
        self.W, self.H = st["page"]
        L, R, T, B = st["m"]
        self.X0, self.X1, self.top, self.bottom = L, self.W - R, T, self.H - B
        self.ctx = new_ctx()
        self.pages = [[]]
        self.y = self.top
        self.panels = []

    def newpage(self):
        self.pages.append([])
        self.y = self.top

    def text_op(self, text, x, y, size, font, bold=False, italic=False, color=INK):
        self.pages[-1].append(("text", text, x, y, size, font, bold, italic, color))

    def emit_lines(self, lines, x, width, size, font, lh, bold=False, italic=False, align="l"):
        nat = natural(self.ctx, size, font)
        for ln in lines:
            if self.y + lh > self.bottom + 0.01:
                self.newpage()
            xx = x
            if align == "c":
                xx = x + (width - line_width(self.ctx, ln, size, font, bold, italic)) / 2
            self.text_op(ln, xx, self.y + (lh - nat) / 2, size, font, bold, italic)
            self.y += lh

    def paragraph(self, kind, text):
        st = self.st
        size, font, lh = st["size"], st["font"], st["pitch"] * st["size"]
        x, width = self.X0, self.X1 - self.X0
        bold = italic = False
        align, before, after = "l", 0, st["gap"]
        if kind == "title":
            size, bold, align, after = size * 1.45, True, "c", st["gap"] + 2
        elif kind == "sub":
            align = "c"
        elif kind == "art":
            bold, before = True, st["gap"] * 1.2
            size = size * 1.04
        elif kind == "cap":
            bold, italic, before = True, st.get("cap_italic", True), 3
            size = size * .96
        elif kind == "note":
            italic, size = True, size * .92
        elif kind == "s":
            x, width = x + 22, width - 22
        lh = st["pitch"] * size
        lines = wrap(self.ctx, text, width, size, font, bold, italic)
        need = before + lh * (min(len(lines), 2) if kind not in ("art", "cap") else len(lines) + 2)
        if self.y + need > self.bottom and self.y > self.top:
            self.newpage()
        elif self.y > self.top:
            self.y += before
        self.emit_lines(lines, x, width, size, font, lh, bold, italic, align)
        self.y += after

    def signature(self, left, right):
        st = self.st
        size, font, lh = st["size"], st["font"], st["pitch"] * st["size"]
        n = max(len(left), len(right))
        if self.y + n * lh + 10 > self.bottom:
            self.newpage()
        self.y += 8
        half = (self.X1 - self.X0) / 2
        y0 = self.y
        for col, rows in enumerate((left, right)):
            self.y = y0
            for i, row in enumerate(rows):
                self.emit_lines([row], self.X0 + col * half, half, size, font, lh, bold=i == 0,
                                italic=row.startswith("("), align="c")
        self.y = y0 + n * lh

    def table(self, tid, follows_caption=0):
        t = self.tables[tid]
        plan = table_plan(self.ctx, t, self.side, self.st, self.X0, self.X1)
        heights, starts, head_h = plan["heights"], plan["starts"], plan["head_h"]
        forced = t["page_rows"][self.side]
        first_h = sum(heights[starts[0][0]:starts[0][1]])
        second_h = sum(heights[starts[1][0]:starts[1][1]]) if len(starts) > 1 else 0
        if self.y + follows_caption + head_h + first_h + second_h > self.bottom and self.y > self.top:
            self.newpage()
        gap_top = self.y
        panel, mine = None, []
        for a, b in starts:
            h = sum(heights[a:b])
            if panel is not None and (a in forced or panel["bottom"] + h > self.bottom):
                panel = None
                self.newpage()
            if panel is None:
                if self.y + head_h + h > self.bottom and self.y > self.top:
                    self.newpage()
                panel = {"page": len(self.pages) - 1, "top": self.y, "bottom": self.y + head_h, "rows": []}
                mine.append(panel)
            top = panel["bottom"]
            for kk in range(a, b):
                panel["rows"].append((kk, top, top + heights[kk]))
                top += heights[kk]
            panel["bottom"] = top
            self.y = top
        for panel in mine:
            self.draw_panel(plan, t, panel)
            self.panels.append({
                "table": tid, "page": panel["page"] + 1,
                "box": [self.X0, panel["top"], self.X1, panel["bottom"]],
                "rows": [{"row": plan["keys"][i], "box": [self.X0, tt, self.X1, bb]} for i, tt, bb in panel["rows"]],
                "columns": plan["bounds"], "header_bottom": panel["top"] + plan["head_h"]})
        self.y += self.st.get("tgap", 9)
        del gap_top

    def draw_panel(self, plan, t, panel):
        o, ops = plan["o"], self.pages[panel["page"]]
        pad, vpad, lh, nat = o["pad"], o["vpad"], plan["lh"], plan["nat"]
        rules, top = o["rules"], panel["top"]
        X0, X1 = self.X0, self.X1
        hh = plan["hh"]
        head_bottom = top + plan["head_h"]
        for cell in plan["hcells"]:
            y0 = top + sum(hh[:cell["r"]])
            y1 = y0 + sum(hh[cell["r"]:cell["r"] + cell["h"]])
            if o.get("head_fill"):
                ops.append(("fill", cell["x0"], y0, cell["x1"] - cell["x0"], y1 - y0, o["head_fill"]))
            if rules == "grid":
                ops.append(("rect", cell["x0"], y0, cell["x1"] - cell["x0"], y1 - y0, o.get("line", (.5, .52, .56)), .5))
            for i, ln in enumerate(cell["lines"]):
                xx = cell["x0"] + pad
                if o.get("hcenter"):
                    xx = cell["x0"] + (cell["x1"] - cell["x0"] - line_width(self.ctx, ln, o["size"], o["font"], True)) / 2
                ops.append(("text", ln, xx, y0 + vpad + i * lh + (lh - nat) / 2, o["size"], o["font"], True, False, INK))
        if rules in ("hrule", "zebra", "box", "none"):
            ops.append(("hline", X0, X1, head_bottom, (.25, .25, .25), 1.0 if rules != "none" else .6))
        if rules in ("hrule", "box"):
            ops.append(("hline", X0, X1, top, (.25, .25, .25), 1.0))
        by_row = {}
        for cell in plan["body"]:
            by_row.setdefault(cell["r"], []).append(cell)
        geo = {i: (tt, bb) for i, tt, bb in panel["rows"]}
        for i, tt, bb in panel["rows"]:
            if rules == "zebra" and i % 2 == 1:
                ops.append(("fill", X0, tt, X1 - X0, bb - tt, (.92, .93, .95)))
            for cell in by_row.get(i, []):
                y0 = geo[i][0]
                y1 = geo[min(i + cell["h"] - 1, max(geo))][1]
                if rules == "grid":
                    ops.append(("rect", cell["x0"], y0, cell["x1"] - cell["x0"], y1 - y0, o.get("line", (.5, .52, .56)), .5))
                color = (.14, .30, .26) if cell["emph"] else INK
                right = o.get("ralign") and NUMBER.fullmatch(cell["value"].strip() or "x") and not cell["emph"]
                for j, ln in enumerate(cell["lines"]):
                    xx = cell["x0"] + pad
                    if right:
                        xx = cell["x1"] - pad - line_width(self.ctx, ln, o["size"], o["font"])
                    ops.append(("text", ln, xx, y0 + vpad + j * lh + (lh - nat) / 2, o["size"], o["font"],
                                cell["bold"], cell["emph"] and not cell["bold"], color))
            if rules == "hrule":
                ops.append(("hline", X0, X1, bb, (.7, .7, .7), .35))
        if rules in ("hrule", "box"):
            ops.append(("hline", X0, X1, panel["bottom"], (.25, .25, .25), 1.0))
        if rules == "box":
            ops.append(("rect", X0, top, X1 - X0, panel["bottom"] - top, (.25, .25, .25), .8))

    def run(self, blocks):
        for i, blk in enumerate(blocks):
            kind = blk[0]
            if kind == "tbl":
                prev = blocks[i - 1][0] if i else None
                self.table(blk[1], 0)
            elif kind == "sig":
                self.signature(blk[1], blk[2])
            elif kind == "pb":
                self.newpage()
            else:
                self.paragraph(kind, blk[1])
        return self


def render_pdf(path, blocks, tables, side, st):
    flow = Flow(st, tables, side).run(blocks)
    npages = len(flow.pages)
    W, H = st["page"]
    meas = flow.ctx
    with cairo.PDFSurface(str(path), W, H) as pdf:
        pdf.set_metadata(cairo.PDF_METADATA_CREATE_DATE, "2026-12-04T00:00:00Z")
        pdf.set_metadata(cairo.PDF_METADATA_MOD_DATE, "2026-12-04T00:00:00Z")
        ctx = cairo.Context(pdf)
        for pno, ops in enumerate(flow.pages, 1):
            extra = []
            hf = st.get("head")
            if hf:
                extra.append(("text", hf[0], st["m"][0], st["m"][2] * .45, 8.5, st["font"], False, False, (.35, .37, .42)))
                right = hf[1]
                extra.append(("text", right, W - st["m"][1] - line_width(meas, right, 8.5, st["font"]),
                              st["m"][2] * .45, 8.5, st["font"], False, False, (.35, .37, .42)))
                extra.append(("hline", st["m"][0], W - st["m"][1], st["m"][2] * .45 + 14, (.6, .6, .6), .4))
            foot = st["foot"].format(p=pno, n=npages)
            fy = H - st["m"][3] * .5
            if st.get("foot_align", "r") == "c":
                fx = (W - line_width(meas, foot, 9, st["font"])) / 2
            else:
                fx = W - st["m"][1] - line_width(meas, foot, 9, st["font"])
            extra.append(("text", foot, fx, fy, 9, st["font"], False, False, (.3, .3, .35)))
            if st.get("foot_left"):
                extra.append(("text", st["foot_left"], st["m"][0], fy, 8.5, st["font"], False, False, (.4, .4, .45)))
            for op in [*ops, *extra]:
                kind = op[0]
                if kind == "text":
                    _, text, x, y, size, font, bold, italic, color = op
                    if not text:
                        continue
                    ctx.set_source_rgb(*color)
                    ctx.move_to(x, y)
                    PangoCairo.show_layout(ctx, text_layout(ctx, text, 5000, size, font, bold, italic))
                elif kind == "fill":
                    _, x, y, w, h, color = op
                    ctx.set_source_rgb(*color)
                    ctx.rectangle(x, y, w, h)
                    ctx.fill()
                elif kind == "rect":
                    _, x, y, w, h, color, lw = op
                    ctx.set_source_rgb(*color)
                    ctx.set_line_width(lw)
                    ctx.rectangle(x, y, w, h)
                    ctx.stroke()
                elif kind == "hline":
                    _, x0, x1, y, color, lw = op
                    ctx.set_source_rgb(*color)
                    ctx.set_line_width(lw)
                    ctx.move_to(x0, y)
                    ctx.line_to(x1, y)
                    ctx.stroke()
            ctx.show_page()
    return flow.panels, npages


# ------------------------------------------------------------------ standard clause pool

STD = {
    "dispute": ("Giải quyết tranh chấp", [
        "Mọi tranh chấp phát sinh từ hợp đồng này được hai bên ưu tiên giải quyết bằng thương lượng trong vòng <<30|45>> ngày kể từ ngày có thông báo bằng văn bản.",
        "Nếu thương lượng không thành, tranh chấp được đưa ra Tòa án nhân dân có thẩm quyền nơi Bên A đặt trụ sở để giải quyết.",
        "Trong thời gian chờ giải quyết, hai bên vẫn phải tiếp tục thực hiện các nghĩa vụ không bị tranh chấp."]),
    "force": ("Bất khả kháng", [
        "Sự kiện bất khả kháng gồm thiên tai, hỏa hoạn, dịch bệnh, chiến tranh hoặc quyết định của cơ quan nhà nước có thẩm quyền mà bên bị ảnh hưởng không thể lường trước và không thể khắc phục.",
        "Bên bị ảnh hưởng phải thông báo cho bên kia trong vòng <<05|07>> ngày làm việc kể từ khi sự kiện xảy ra và gửi kèm tài liệu chứng minh.",
        "Thời hạn thực hiện nghĩa vụ được gia hạn tương ứng với thời gian sự kiện bất khả kháng kéo dài."]),
    "secret": ("Bảo mật thông tin", [
        "Mỗi bên có trách nhiệm giữ bí mật mọi thông tin kỹ thuật và thương mại nhận được từ bên kia trong quá trình thực hiện hợp đồng.",
        "Nghĩa vụ bảo mật còn hiệu lực <<02|03>> năm kể từ ngày hợp đồng chấm dứt."]),
    "general": ("Điều khoản chung", [
        "Hợp đồng này có hiệu lực kể từ ngày ký và được lập thành <<02|04>> bản có giá trị pháp lý như nhau, mỗi bên giữ một bản.",
        "Mọi sửa đổi, bổ sung hợp đồng phải được lập thành văn bản và có chữ ký của đại diện có thẩm quyền của hai bên.",
        "Các phụ lục kèm theo là một phần không tách rời của hợp đồng."]),
    "terminate": ("Chấm dứt hợp đồng", [
        "Hợp đồng chấm dứt khi hai bên hoàn thành nghĩa vụ hoặc khi một bên vi phạm nghiêm trọng mà không khắc phục sau <<15|10>> ngày kể từ khi nhận thông báo.",
        "Bên vi phạm phải bồi thường thiệt hại thực tế phát sinh cho bên còn lại theo quy định của pháp luật."]),
    "safety": ("An toàn lao động và môi trường", [
        "Bên B chịu trách nhiệm đảm bảo an toàn lao động, phòng cháy chữa cháy và vệ sinh môi trường trong suốt quá trình thực hiện.",
        "Mọi tai nạn xảy ra do Bên B không tuân thủ quy định an toàn do Bên B tự chịu trách nhiệm."]),
    "penalty": ("Phạt vi phạm", [
        "Bên nào vi phạm nghĩa vụ thanh toán hoặc giao hàng bị phạt <<0,05|0,1>>% giá trị phần nghĩa vụ chậm thực hiện cho mỗi ngày chậm.",
        "Tổng mức phạt không vượt quá <<08|10>>% giá trị hợp đồng."]),
}


def std(key, *, drop=(), extra=()):
    title, clauses = STD[key]
    return A(key, title, *[("c", c) for i, c in enumerate(clauses) if i not in drop], *extra)


def parties(name, no, a, b, place="Hà Nội"):
    return [("title", name), ("sub", f"Số: {no}"),
            ("p", f"Hôm nay, ngày <<05|12>> tháng <<03|04>> năm 2026, tại {place}, các bên gồm:"),
            ("p", f"BÊN A (Bên mua/Bên giao việc): {a}"),
            ("p", f"BÊN B (Bên bán/Bên nhận việc): {b}"),
            ("p", "Hai bên thống nhất ký kết hợp đồng với các điều khoản sau đây:")]


SIG = [("sig", ["ĐẠI DIỆN BÊN A", "(Ký, ghi rõ họ tên, đóng dấu)", "", "", "", "Giám đốc"],
        ["ĐẠI DIỆN BÊN B", "(Ký, ghi rõ họ tên, đóng dấu)", "", "", "", "Tổng giám đốc"])]


# ------------------------------------------------------------------ pair builders
# Each builder returns dict(doc, tables, style={old,new}, slug, blurb, notes, facts).

def S(font, size, pitch, margins, page=A4P, gap=5, head=None, foot="Trang {p}/{n}", t=None, **extra):
    return dict(font=font, size=size, pitch=pitch, m=margins, page=page, gap=gap, head=head, foot=foot,
                t=t, **extra)


def T(font, size, pitch, rules, pad=4, vpad=3, min_h=0, head_fill=(.90, .92, .95), **extra):
    return dict(font=font, size=size, pitch=pitch, rules=rules, pad=pad, vpad=vpad, min_h=min_h,
                head_fill=head_fill, **extra)


# ---------------------------------------------------------------- 41: construction, 47-row bill
def pair41():
    rng = random.Random(SEED + 41)
    G = [("A", "PHẦN MÓNG", [("Đào đất hố móng bằng máy", "m3"), ("Đắp cát nền công trình", "m3"),
          ("Bê tông lót móng M100", "m3"), ("Cốt thép móng D<=18", "tấn"), ("Ván khuôn móng", "m2"),
          ("Bê tông móng M250", "m3"), ("Cốt thép giằng móng", "tấn"), ("Chống thấm hố móng", "m2"),
          ("Lấp đất hố móng", "m3"), ("Vận chuyển đất thừa", "m3")]),
         ("B", "PHẦN THÂN", [("Bê tông cột M300", "m3"), ("Cốt thép cột D<=18", "tấn"), ("Ván khuôn cột", "m2"),
          ("Bê tông dầm sàn M300", "m3"), ("Cốt thép sàn D<=10", "tấn"), ("Ván khuôn sàn", "m2"),
          ("Xây tường gạch 220", "m3"), ("Xây tường gạch 110", "m3"), ("Bê tông lanh tô", "m3"),
          ("Giàn giáo thép", "m2")]),
         ("C", "PHẦN HOÀN THIỆN", [("Trát tường dày 15", "m2"), ("Sơn nước trong nhà", "m2"),
          ("Sơn nước ngoài nhà", "m2"), ("Lát nền gạch 600x600", "m2"), ("Ốp gạch nhà vệ sinh", "m2"),
          ("Lắp cửa nhôm kính", "m2"), ("Lắp trần thạch cao", "m2"), ("Nhân công hoàn thiện", "công"),
          ("Chống thấm sàn mái", "m2"), ("Lan can inox", "m")]),
         ("D", "PHẦN ĐIỆN NƯỚC", [("Đi dây điện âm tường", "m"), ("Lắp tủ điện tổng", "bộ"),
          ("Lắp ống nước PPR D25", "m"), ("Lắp bồn nước inox", "bộ"), ("Lắp thiết bị vệ sinh", "bộ"),
          ("Vật tư phụ", "lô"), ("Lắp đèn chiếu sáng", "bộ"), ("Thoát nước mưa D90", "m"),
          ("Vật tư phụ", "lô"), ("Nhân công hoàn thiện", "công")])]
    recs, item_keys, group_keys = [], [], []
    for g, name, items in G:
        group_keys.append(k(len(recs)))
        recs.append((g, name, "", "", "", "", ""))
        for n, (label, unit) in enumerate(items, 1):
            qty = {"m3": rng.randrange(6, 180), "tấn": rng.randrange(2, 40), "m2": rng.randrange(80, 900),
                   "bộ": rng.randrange(2, 30), "m": rng.randrange(40, 600), "lô": 1,
                   "công": rng.randrange(60, 400)}[unit]
            price = rng.randrange(25, 2400) * 1000 if unit not in ("tấn",) else rng.randrange(14, 19) * 1_000_000
            item_keys.append(k(len(recs)))
            recs.append((str(n), label, unit, str(qty), money(price), money(qty * price), ""))
    bill = mk("bill", [("stt", "STT", 6.5), ("item", "Hạng mục công việc", 29.5), ("unit", "ĐVT", 7),
                        ("qty", "Khối lượng", 10), ("price", "Đơn giá (đồng)", 14), ("amount", "Thành tiền (đồng)", 16),
                        ("note", "Ghi chú", 17)], recs,
              opts={"old": {"ralign": True}, "new": {"ralign": True}})
    old_rows = bill["old"]["rows"]
    notes = {item_keys[3]: "Theo bản vẽ KC-02", item_keys[12]: "Thép CB400", item_keys[25]: "Gồm vật tư phụ",
             item_keys[31]: "Tạm tính"}
    for kk, v in notes.items():
        old_rows[kk]["note"] = v
    total = sum(int(num(old_rows[kk]["amount"])) for kk in item_keys)
    base = len(recs)
    for j, (label, amount) in enumerate((("Cộng giá trị trước thuế", total), ("Thuế GTGT 8%", total * 8 // 100),
                                        ("Giá trị hợp đồng", total + total * 8 // 100))):
        old_rows[k(base + j)] = {c: "" for c in bill["old"]["columns"]}
        old_rows[k(base + j)].update(item=label, amount=money(amount))
        bill["old"]["order"].append(k(base + j))
    bill["new"] = deepcopy(bill["old"])
    for gk in group_keys:
        span(bill, ("old", "new"), gk, "item", w=5)
    # edits to NEW
    reprice(bill, item_keys[0], qty="152")
    reprice(bill, item_keys[3], price="16.800.000")
    reprice(bill, item_keys[5], qty="58", price="1.395.000")
    reprice(bill, item_keys[8], qty="210")
    reprice(bill, item_keys[13], price="388.000")
    reprice(bill, item_keys[17], qty="9,5")
    reprice(bill, item_keys[22], price="212.500")
    reprice(bill, item_keys[26], qty="420")
    reprice(bill, item_keys[29], price="-85.000")   # becomes a credit (negative)
    reprice(bill, item_keys[34], qty="14")
    reprice(bill, item_keys[37], price="1.250.000")
    setc(bill, item_keys[5], "item", "Bê tông móng M300")
    setc(bill, item_keys[9], "unit", "m³")
    setc(bill, item_keys[3], "note", "")                         # cleared
    setc(bill, item_keys[14], "note", "Thép CB500")               # filled
    setc(bill, item_keys[31], "note", "Đã gồm vận chuyển")        # text edit
    delrow(bill, item_keys[2], item_keys[16], item_keys[33])
    addrow(bill, "n01", dict(stt="11", item="Bơm bê tông móng", unit="m3", qty="64", price="145.000",
                             amount="9.280.000", note="Mới bổ sung"), at=bill["new"]["order"].index(item_keys[9]) + 1)
    addrow(bill, "n02", dict(stt="11", item="Vận chuyển thép", unit="tấn", qty="18", price="650.000",
                             amount="11.700.000"), at=bill["new"]["order"].index(item_keys[19]) + 1)
    addrow(bill, "n03", dict(stt="11", item="Vật tư phụ", unit="lô", qty="1", price="18.000.000",
                             amount="18.000.000", note="Trùng nhãn với dòng cũ"), at=bill["new"]["order"].index(item_keys[39]) + 1)
    moverow(bill, item_keys[6], bill["new"]["order"].index(item_keys[11]) + 1)
    moverow(bill, item_keys[24], bill["new"]["order"].index(item_keys[20]))
    live = [kk for kk in bill["new"]["order"] if kk in bill["new"]["rows"] and kk not in group_keys
            and kk not in (k(base), k(base + 1), k(base + 2))]
    new_total = sum(int(num(bill["new"]["rows"][kk]["amount"])) for kk in live)
    vat = new_total * 8 // 100
    setc(bill, k(base), "amount", money(new_total))
    setc(bill, k(base + 1), "amount", money(vat))
    setc(bill, k(base + 2), "amount", money(new_total + vat))
    probe(bill, (item_keys[1], "item"), (item_keys[20], "item"), (item_keys[28], "item"))
    bill["page_rows"]["new"] = {bill["new"]["order"].index(group_keys[2])}

    pay = mk("payment", [("dot", "Đợt", 7), ("content", "Nội dung thanh toán", 38), ("pct", "Tỷ lệ", 10),
                          ("amount", "Số tiền (đồng)", 18), ("due", "Thời hạn", 27)], [
        ("1", "Tạm ứng khi ký hợp đồng", "20%", money(total * 20 // 100), "Trong 07 ngày kể từ ngày ký"),
        ("2", "Hoàn thành phần móng", "25%", money(total * 25 // 100), "15/04/2026"),
        ("3", "Hoàn thành phần thân", "25%", money(total * 25 // 100), "30/06/2026"),
        ("4", "Hoàn thành phần hoàn thiện", "20%", money(total * 20 // 100), "15/09/2026"),
        ("5", "Quyết toán và giữ lại bảo hành", "10%", money(total * 10 // 100), "Sau 12 tháng bảo hành")],
        opts={"old": {"ralign": False}, "new": {}})
    setm(pay, k(0), pct="15%", amount=money(total * 15 // 100))
    setm(pay, k(1), pct="30%", amount=money(total * 30 // 100), due="30/04/2026")
    setc(pay, k(4), "due", "Sau 24 tháng bảo hành")
    setc(pay, k(3), "amount", money(total * 20 // 100 + 1_500_000))
    probe(pay, (k(2), "content"))

    prog = mk("progress", [("stage", "Giai đoạn", 30), ("start", "Bắt đầu", 17), ("end", "Kết thúc", 17),
                            ("days", "Thời lượng", 14), ("owner", "Phụ trách", 22)], [
        ("Chuẩn bị mặt bằng", "01/04/2026", "10/04/2026", "10 ngày", "Ban chỉ huy"),
        ("Thi công phần móng", "11/04/2026", "20/05/2026", "40 ngày", "Đội 1"),
        ("Thi công phần thân", "21/05/2026", "25/08/2026", "97 ngày", "Đội 2"),
        ("Hoàn thiện và điện nước", "26/08/2026", "30/10/2026", "66 ngày", "Đội 3"),
        ("Nghiệm thu bàn giao", "31/10/2026", "15/11/2026", "16 ngày", "Hai bên")],
        opts={"old": {"hcenter": True}, "new": {"hcenter": True}})
    setm(prog, k(1), end="30/05/2026", days="50 ngày")
    setm(prog, k(2), start="31/05/2026", days="87 ngày")
    setm(prog, k(4), end="30/11/2026", days="31 ngày")
    addrow(prog, "n01", dict(stage="Chạy thử hệ thống", start="01/11/2026", end="10/11/2026", days="10 ngày",
                             owner="Đội 3"), at=4)
    delrow(prog, k(0))

    warranty = mk("warranty", [("item", "Hạng mục bảo hành", 40), ("months", "Thời hạn (tháng)", 22),
                                ("hold", "Tỷ lệ giữ lại", 18)], [
        ("Kết cấu bê tông cốt thép", "24", "5%"), ("Chống thấm", "12", "3%"),
        ("Thiết bị điện nước", "12", "2%"), ("Sơn và hoàn thiện", "06", "0%")])
    insurance = mk("insurance", [("kind", "Loại bảo hiểm", 36), ("insurer", "Đơn vị bảo hiểm", 28),
                                  ("limit", "Mức bảo hiểm (đồng)", 22), ("term", "Hiệu lực", 14)], [
        ("Bảo hiểm mọi rủi ro xây dựng", "Bảo Việt", "5.000.000.000", "12 tháng"),
        ("Bảo hiểm trách nhiệm bên thứ ba", "PVI", "1.000.000.000", "12 tháng"),
        ("Bảo hiểm người lao động", "Bảo Minh", "(300.000.000)", "12 tháng")])
    warranty["new"] = {"columns": [], "rows": {}, "order": []}
    insurance["old"] = {"columns": [], "rows": {}, "order": []}

    doc = dict(
        pre=parties("HỢP ĐỒNG THI CÔNG XÂY LẮP TRỌN GÓI", "12/2026/HĐ-XL",
                    "Công ty Cổ phần Đầu tư Phát triển Nhà Xanh, MST 0101234567, đại diện: Ông Trần Văn Hải",
                    "Công ty TNHH Xây dựng Bình An, MST 0109876543, đại diện: Bà Lê Thị Mai"),
        post=SIG,
        arts={
            "scope": A("scope", "Đối tượng và phạm vi công việc",
                       ("c", "Bên B nhận thi công trọn gói công trình nhà làm việc 5 tầng tại lô đất CN3, khu công nghiệp Quang Minh theo hồ sơ thiết kế đã được Bên A phê duyệt."),
                       ("c", "Phạm vi gồm phần móng, phần thân, hoàn thiện và hệ thống điện nước nội bộ theo bảng khối lượng tại Điều {ref:price}."),
                       ("c", "Bên B <<được|không được>> giao thầu lại toàn bộ hoặc một phần công việc cho nhà thầu phụ nếu chưa có chấp thuận bằng văn bản của Bên A."),
                       V(("c", "Khối lượng phát sinh ngoài hợp đồng chỉ được thanh toán khi có biên bản xác nhận của hai bên."), None)),
            "time": A("time", "Tiến độ thực hiện",
                      ("c", "Thời gian thi công là <<228|243>> ngày kể từ ngày <<01/04/2026|01/04/2026>> theo tiến độ dưới đây."),
                      ("cap", "Bảng tiến độ thi công"), ("tbl", "progress"),
                      ("c", "Chậm tiến độ quá <<10|07>> ngày do lỗi của Bên B thì bị xử lý theo Điều {ref:penalty}.")),
            "price": A("price", "Giá hợp đồng",
                       ("c", "Giá hợp đồng là giá trọn gói, đã bao gồm thuế giá trị gia tăng, được xác định theo bảng khối lượng và đơn giá dưới đây."),
                       ("cap", "Bảng khối lượng và đơn giá"), ("tbl", "bill"),
                       ("c", "Đơn giá không điều chỉnh trong suốt thời gian thực hiện hợp đồng, trừ trường hợp Nhà nước thay đổi chính sách thuế.")),
            "pay": A("pay", "Thanh toán",
                     ("c", "Bên A thanh toán cho Bên B bằng chuyển khoản theo các đợt sau."),
                     ("cap", "Lịch thanh toán"), ("tbl", "payment"),
                     ("c", "Hồ sơ thanh toán gồm biên bản nghiệm thu khối lượng, hóa đơn hợp lệ và đề nghị thanh toán của Bên B.")),
            "advance": A("advance", "Tạm ứng và điều kiện thanh toán",
                         ("c", "Bên A tạm ứng cho Bên B sau khi Bên B nộp bảo lãnh tạm ứng của ngân hàng có giá trị tương đương số tiền tạm ứng."),
                         ("c", "Bên A thanh toán cho Bên B bằng chuyển khoản trong vòng 10 ngày kể từ khi nhận đủ hồ sơ hợp lệ theo các đợt sau."),
                         ("cap", "Lịch thanh toán"), ("tbl", "payment"),
                         ("c", "Hồ sơ thanh toán gồm biên bản nghiệm thu khối lượng, hóa đơn hợp lệ, đề nghị thanh toán và chứng từ bảo lãnh.")),
            "warranty": A("warranty", "Bảo hành công trình",
                          ("c", "Thời hạn bảo hành tính từ ngày ký biên bản nghiệm thu bàn giao theo bảng dưới đây."),
                          V(("cap", "Bảng thời hạn bảo hành"), ("cap", "Bảng bảo hiểm công trình")),
                          V(("tbl", "warranty"), ("tbl", "insurance")),
                          ("c", "Trong thời gian bảo hành, Bên B <<phải|không phải>> sửa chữa khuyết tật trong vòng <<07|05>> ngày kể từ khi nhận thông báo.")),
            "duty": A("duty", "Trách nhiệm của các bên",
                      ("c", "Bên A bàn giao mặt bằng sạch, cấp điện nước tạm phục vụ thi công và thanh toán đúng hạn."),
                      ("c", "Bên B tổ chức thi công đúng thiết kế, bảo đảm chất lượng vật liệu và an toàn lao động."),
                      ("s", "a) Bên B lập nhật ký thi công hằng ngày và gửi báo cáo tuần cho Bên A."),
                      ("s", "b) Bên B chịu trách nhiệm bảo vệ công trình cho đến khi bàn giao.")),
            "penalty": std("penalty"),
            "safety": std("safety"),
            "force": std("force", drop=(2,)),
            "dispute": std("dispute"),
            "general": std("general"),
        },
        order={"old": ["scope", "time", "price", "pay", "warranty", "duty", "penalty", "force", "dispute", "general"],
               "new": ["scope", "time", "price", "duty", "warranty", "advance", "penalty", "safety", "force", "general"]})
    base_t = T("Liberation Serif", 9.2, 1.25, "grid", head_fill=(.88, .89, .92))
    old_st = S("Liberation Serif", 11.5, 1.45, (70, 56, 64, 60), head=("HỢP ĐỒNG THI CÔNG XÂY LẮP TRỌN GÓI", "Số 12/2026/HĐ-XL"), t=base_t)
    new_st = S("Liberation Serif", 11.5, 1.45, (70, 56, 64, 60), head=("HỢP ĐỒNG THI CÔNG XÂY LẮP TRỌN GÓI", "Số 12/2026/HĐ-XL"), t=base_t)
    return dict(slug="xay-lap-tron-goi", doc=doc, tables=[bill, pay, prog, warranty, insurance], style=(old_st, new_st),
                blurb="Construction contract: 47-row bill with merged group rows, whole payment table moved between articles, table replaced (warranty->insurance), article add/delete/renumber, negation flips.",
                notes=["Group rows (A-D) are merged across item..note on both sides; covered cells ''.",
                       "Duplicate labels: 'Vật tư phụ' (x2 + 1 added), 'Nhân công hoàn thiện' (x2); identity is by row key.",
                       "Row 'n03' (Vật tư phụ) is an ADDED row even though its label equals existing rows.",
                       "'payment' is the same logical table moved from article 4 (OLD) to article 6 (NEW, different article with new surrounding clauses); table id unchanged.",
                       "warranty (old only) and insurance (new only) are distinct logical tables: whole-table delete + add, not a rewrite.",
                       "Prose edits (negations, durations, deleted/added clauses) are layout, not scored."])


# ---------------------------------------------------------------- 42: structure-only lease
def pair42():
    rng = random.Random(SEED + 42)
    spec = [("item", "Hạng mục", 30), ("area", "Diện tích (m2)", 14), ("price", "Đơn giá (đồng/m2)", 18),
            ("amount", "Thành tiền/tháng (đồng)", 22), ("note", "Điều kiện", 26)]

    def rent(tid, block, base):
        names = ["Kho chính", "Khu đóng gói", "Văn phòng điều hành", "Bãi xe nâng", "Khu lạnh", "Phòng họp",
                 "Hành lang kỹ thuật", "Khu để pallet"]
        recs = []
        for i, nm in enumerate(names):
            area = base + 40 * i + rng.randrange(0, 30)
            price = (62 + 4 * (i % 3)) * 1000
            recs.append((nm, str(area), money(price), money(area * price), "Theo hợp đồng" if i % 2 else "Đã gồm điện"))
        # rows with empty trailing cells (to be merged in NEW)
        recs[5] = (names[5], "35", "Theo thỏa thuận", "", "")
        recs[6] = (names[6], "60", "Miễn phí", "", "")
        return mk(tid, spec, recs, opts={"old": {}, "new": {}})

    ra, rb, rc = rent("rent_a", "A", 520), rent("rent_b", "B", 480), rent("rent_c", "C", 560)
    # near-duplicates: same labels, only B/C values differ
    for t in (rb, rc):
        for kk in ("r00", "r01"):
            for col in ("area", "amount"):
                t["old"]["rows"][kk][col] = money(num(t["old"]["rows"][kk][col]) + 7)
        t["new"] = deepcopy(t["old"])
    # --- structure edits only
    neworder(ra, ["r03", "r00", "r01", "r02", "r04", "r07", "r05", "r06"])
    ra["opts"] = {"old": {"rules": "none"}, "new": {"rules": "grid"}}
    span(ra, "new", "r05", "price", w=3)
    span(ra, "new", "r06", "price", w=3)
    newcols(rb, "item price area amount note")
    rb["opts"] = {"old": {"rules": "none"}, "new": {"rules": "zebra"}}
    span(rb, "old", "r05", "price", w=3)       # merged in OLD, split in NEW
    span(rb, "old", "r06", "price", w=3)
    newcols(rc, "item area price amount note remark", remark=("Ghi chú", 14, ""))
    addrow(rc, "n01", {}, at=3)                 # an empty row
    rc["opts"] = {"old": {"rules": "none"}, "new": {"rules": "none"}}
    rc["page_rows"]["new"] = {5}

    names = ["Xe nâng điện", "Xe nâng dầu", "Pallet nhựa", "Pallet gỗ", "Giá kệ chọn lọc", "Giá kệ drive-in",
             "Máy cuốn màng", "Cân sàn 3 tấn", "Máy quét mã vạch", "Máy in nhãn", "Bình chữa cháy", "Quạt công nghiệp",
             "Đèn nhà xưởng", "Tủ điện phụ"]
    hand = mk("handover", [("item", "Thiết bị", 26), ("qty", "Số lượng", 11), ("cond", "Tình trạng", 20),
                            ("loc", "Vị trí", 20), ("date", "Ngày bàn giao", 16), ("val", "Giá trị (đồng)", 18)],
              [(nm, str(rng.randrange(1, 40)), rng.choice(["Mới 100%", "Đã qua sử dụng", "Cần bảo dưỡng"]),
                "Kho " + "ABC"[i % 3], f"{10 + i}/03/2026", money(rng.randrange(8, 400) * 500_000))
               for i, nm in enumerate(names)])
    hand["hdr"] = {"old": None, "new": group_header({"cond": "Hiện trạng", "loc": "Hiện trạng"}, 2)}
    hand["opts"] = {"old": {"rules": "hrule"}, "new": {"rules": "hrule"}}
    neworder(hand, ["r02", "r03", "r00", "r01"] + [f"r{i:02d}" for i in range(4, 14)][::-1])
    hand["page_rows"]["new"] = {4}
    probe(hand, ("r07", "item"), ("r09", "loc"))

    svc = mk("services", [("svc", "Dịch vụ", 30), ("unit", "ĐVT", 10), ("fee", "Phí", 20), ("cycle", "Chu kỳ", 20)], [
        ("Vệ sinh", "tháng", "4.500.000", "Hằng tháng"), ("Bảo vệ", "tháng", "9.000.000", "Hằng tháng"),
        ("Phòng cháy", "quý", "6.000.000", "Hằng quý"), ("Xử lý rác", "tháng", "1.200.000", "Hằng tháng")],
        opts={"old": {"rules": "hrule"}, "new": {"rules": "hrule"}})
    neworder(svc, ["r03", "r02", "r01", "r00"])

    doc = dict(
        pre=parties("HỢP ĐỒNG THUÊ KHO VÀ NHÀ XƯỞNG", "07/2026/HĐTK",
                    "Công ty TNHH Bất động sản Công nghiệp Việt Hà, đại diện: Bà Phạm Thu Hương",
                    "Công ty Cổ phần Logistics Sao Mai, đại diện: Ông Đỗ Quang Vinh", "Hải Phòng"),
        post=SIG,
        arts={
            "object": A("object", "Đối tượng thuê",
                        ("c", "Bên A cho Bên B thuê ba khu kho và nhà xưởng thuộc cụm công nghiệp Đình Vũ, thành phố Hải Phòng."),
                        ("c", "Hiện trạng khu thuê được ghi nhận trong biên bản bàn giao kèm theo hợp đồng này.")),
            "rent": A("rent", "Giá thuê và phương thức thanh toán",
                      ("c", "Giá thuê từng khu được xác định theo diện tích sử dụng thực tế như sau."),
                      ("cap", "Khu A"), ("tbl", "rent_a"),
                      ("cap", "Khu B"), ("tbl", "rent_b"),
                      ("cap", "Khu C"), ("tbl", "rent_c"),
                      ("c", "Bên B thanh toán tiền thuê hằng tháng vào ngày 05 của tháng kế tiếp, chuyển khoản vào tài khoản của Bên A.")),
            "term": A("term", "Thời hạn thuê",
                      ("c", "Thời hạn thuê là 36 tháng kể từ ngày bàn giao mặt bằng."),
                      ("c", "Hai bên đàm phán gia hạn trước khi hết hạn ít nhất 90 ngày."),
                      V(None, ("cap", "Bảng phí dịch vụ")), V(None, ("tbl", "services"))),
            "handover": A("handover", "Bàn giao thiết bị",
                          ("c", "Bên A bàn giao cho Bên B các thiết bị kèm theo mặt bằng theo danh mục dưới đây."),
                          ("cap", "Danh mục thiết bị bàn giao"), ("tbl", "handover"),
                          ("c", "Bên B hoàn trả thiết bị trong tình trạng hoạt động bình thường khi hết hạn thuê.")),
            "services": A("services", "Dịch vụ đi kèm",
                          ("c", "Bên A cung cấp các dịch vụ vệ sinh, bảo vệ và phòng cháy theo biểu phí sau."),
                          V(("cap", "Bảng phí dịch vụ"), None), V(("tbl", "services"), None),
                          ("c", "Phí dịch vụ được điều chỉnh theo thỏa thuận bằng văn bản của hai bên.")),
            "duty": A("duty", "Quyền và nghĩa vụ của các bên",
                      ("c", "Bên A bảo đảm quyền sử dụng ổn định và hạ tầng điện nước cho Bên B."),
                      ("c", "Bên B sử dụng đúng mục đích, không cho thuê lại khi chưa có chấp thuận của Bên A.")),
            "terminate": std("terminate"), "dispute": std("dispute"), "general": std("general"),
        },
        order={"old": ["object", "rent", "term", "handover", "services", "duty", "terminate", "dispute", "general"],
               "new": ["object", "rent", "term", "services", "duty", "handover", "terminate", "dispute", "general"]})
    old_st = S("DejaVu Sans", 9.5, 1.15, (50, 50, 58, 54), head=("HỢP ĐỒNG THUÊ KHO VÀ NHÀ XƯỞNG", "Số 07/2026/HĐTK"),
               foot="Trang {p} trên {n}", t=T("DejaVu Sans", 8.4, 1.1, "grid", pad=3.5, vpad=2.5, head_fill=(.93, .93, .93)))
    new_st = S("DejaVu Sans", 9.5, 1.15, (50, 50, 58, 54), head=("HỢP ĐỒNG THUÊ KHO VÀ NHÀ XƯỞNG", "Số 07/2026/HĐTK"),
               foot="Trang {p} trên {n}", t=T("DejaVu Sans", 8.4, 1.1, "grid", pad=3.5, vpad=2.5, head_fill=(.93, .93, .93)))
    return dict(slug="thue-kho-cau-truc", doc=doc, tables=[ra, rb, rc, hand, svc], style=(old_st, new_st),
                structure_only=True,
                blurb="STRUCTURE ONLY (zero value changes): articles reordered/renumbered, table moved across articles, rows/cols reordered, empty row/col added, merge/split of empty cells, borderless->ruled/zebra, 1->2-row repeated header, repagination; 3 near-duplicate rent tables without id column.",
                notes=["Zero expected_changes by construction. Added empty row 'n01' and empty column 'remark' carry no values so they are not cells.",
                       "Merged cells hold the anchor value and ''-covered cells on both sides (rent_a NEW merges, rent_b OLD merges -> split in NEW).",
                       "Header group label 'Hiện trạng' added in NEW is header text (layout), not body.",
                       "rent_a/b/c share row labels; rent_b/c differ from rent_a only by small numerics in two rows."])


# ---------------------------------------------------------------- 43: >50% cells change, 13 columns, pitch 1.0
def pair43():
    rng = random.Random(SEED + 43)
    spec = [("code", "Mã", 6), ("item", "Tên thiết bị", 15), ("model", "Model", 9), ("brand", "Hãng", 7),
            ("qty", "SL", 4.5), ("unit", "ĐVT", 5), ("price", "Đơn giá", 9), ("amount", "Thành tiền", 10.5),
            ("vat", "VAT", 5), ("vatamt", "Tiền VAT", 8.5), ("total", "Tổng cộng", 10.5), ("cur", "Tiền tệ", 5),
            ("days", "Giao hàng", 7)]
    items = [("Máy bơm ly tâm", "CP-40", "Ebara"), ("Máy bơm chìm", "SB-22", "Pentax"), ("Biến tần 15kW", "VF-15", "ABB"),
             ("Van bướm DN200", "VB-200", "Tomoe"), ("Van cổng DN100", "VC-100", "Kitz"), ("Đồng hồ áp lực", "PG-10", "Wika"),
             ("Cảm biến mức", "LS-3", "Endress"), ("Tủ điều khiển", "TD-06", "Schneider"), ("Cáp điện 3x25", "CV-25", "Cadivi"),
             ("Ống thép DN150", "OT-150", "Hòa Phát"), ("Khớp nối mềm", "KN-80", "Tozen"), ("Máy nén khí", "MK-7", "Atlas"),
             ("Quạt thông gió", "QT-45", "Soler"), ("Bộ lọc nước", "BL-12", "Pall"), ("Máy phát điện 100kVA", "GN-100", "Cummins"),
             ("Bình tích áp", "BT-300", "Varem"), ("Thiết bị đo lưu lượng", "FM-6", "Siemens"), ("Bơm định lượng", "DP-2", "Grundfos"),
             ("Đèn LED 150W", "LD-150", "Rạng Đông"), ("Máy biến áp 400kVA", "MB-400", "Thibidi"),
             ("Bộ lưu điện 10kVA", "UP-10", "Santak"), ("Tủ phân phối", "PP-02", "ABB")]
    recs = []
    for i, (nm, md, br) in enumerate(items):
        qty = rng.randrange(2, 24)
        price = rng.randrange(8, 480) * 100_000
        amount = qty * price
        vat = amount // 10
        recs.append((f"TB{i + 1:02d}", nm, md, br, str(qty), "bộ" if i % 4 else "cái", money(price), money(amount),
                     "10%", money(vat), money(amount + vat), "VND", f"{20 + 5 * (i % 4)} ngày"))
    q = mk("quote", spec, recs, opts={"old": {"ralign": True}, "new": {"ralign": True}})
    for i, row in enumerate(items):
        kk = k(i)
        r = q["new"]["rows"][kk]
        qty = int(num(r["qty"]))
        if i % 3 == 1:
            qty += 2
        price = int(round(num(r["price"]) * (1.07 if i % 2 else 0.94) / 1000) * 1000)
        amount = qty * price
        vatrate = 8 if i % 5 else 10
        vat = amount * vatrate // 100
        upd(q, kk, price=money(price), amount=money(amount), vat=f"{vatrate}%", vatamt=money(vat), total=money(amount + vat))
        if i % 3 == 1:
            setc(q, kk, "qty", str(qty))
        if i % 4 == 2:
            setc(q, kk, "cur", "USD")
        if i % 2 == 0:
            setc(q, kk, "days", f"{45 + 5 * (i % 3)} ngày")
    delrow(q, "r05", "r17")
    addrow(q, "n01", dict(code="TB23", item="Biến áp cách ly", model="CL-5", brand="Lioa", qty="3", unit="cái",
                          price="12.400.000", amount="37.200.000", vat="8%", vatamt="2.976.000", total="40.176.000",
                          cur="VND", days="60 ngày"), at=9)
    addrow(q, "n02", dict(code="TB24", item="Đồng hồ nước DN80", model="WM-80", brand="Itron", qty="12", unit="cái",
                          price="(1.250.000)", amount="(15.000.000)", vat="8%", vatamt="(1.200.000)",
                          total="(16.200.000)", cur="VND", days="30 ngày"), at=15)
    neworder(q, [kk for kk in ["r01", "r00"] + [x for x in q["new"]["order"] if x not in ("r00", "r01")]])
    newcols(q, "code item model qty unit price amount vat vatamt total cur days warranty",
            warranty=("Bảo hành", 7, {kk: f"{12 + 6 * (n % 3)} tháng" for n, kk in enumerate(q["new"]["order"])}))
    q["opts"] = {"old": {"rules": "zebra", "ralign": True}, "new": {"rules": "zebra", "ralign": True}}
    probe(q, ("r03", "item"), ("r08", "item"))

    disc = mk("discount", [("tier", "Bậc giá trị đơn hàng", 30), ("rate", "Tỷ lệ chiết khấu", 18), ("cap", "Trần chiết khấu (đồng)", 24),
                            ("cond", "Điều kiện áp dụng", 28)], [
        ("Từ 100.000.000 đến 500.000.000", "1,5%", "7.500.000", "Thanh toán trong 15 ngày"),
        ("Từ 500.000.001 đến 1.000.000.000", "2,5%", "25.000.000", "Thanh toán trong 15 ngày"),
        ("Từ 1.000.000.001 đến 3.000.000.000", "3,0%", "90.000.000", "Thanh toán trong 30 ngày"),
        ("Trên 3.000.000.000", "3,5%", "150.000.000", "Thanh toán trong 30 ngày"),
        ("Hàng lỗi hoàn trả", "-5,0%", "(20.000.000)", "Trong 07 ngày kể từ ngày nhận"),
        ("Khách hàng thân thiết", "0,5%", "5.000.000", "Hợp đồng thứ ba trở đi")])
    for i, (rate, cap, cond) in enumerate([("1,0%", "5.000.000", "Thanh toán trong 10 ngày"),
                                            ("2,0%", "20.000.000", "Thanh toán trong 10 ngày"),
                                            ("2,5%", "75.000.000", "Thanh toán trong 20 ngày"),
                                            ("3,0%", "120.000.000", "Thanh toán trong 20 ngày"),
                                            ("-7,5%", "(30.000.000)", "Trong 05 ngày kể từ ngày nhận"),
                                            ("1,0%", "10.000.000", "Hợp đồng thứ hai trở đi")]):
        setm(disc, k(i), rate=rate, cap=cap, cond=cond)

    def terms(tid, zone, d0):
        return mk(tid, [("stage", "Đợt giao", 22), ("date", "Ngày giao", 16), ("place", "Địa điểm", 26), ("qty", "Số thiết bị", 14),
                        ("dur", "Thời gian lắp đặt", 18)], [
            ("Đợt 1", f"{d0}/06/2026", f"Trạm {zone} số 1", "8", "15 ngày"),
            ("Đợt 2", f"{d0 + 10}/07/2026", f"Trạm {zone} số 2", "6", "10 ngày"),
            ("Đợt 3", f"{d0 + 5}/08/2026", f"Trạm {zone} số 3", "5", "12 ngày"),
            ("Đợt 4", f"{d0 + 15}/09/2026", f"Trạm {zone} số 4", "3", "07 ngày")])
    ta, tb = terms("terms_east", "Đông", 10), terms("terms_west", "Tây", 12)
    for tt, shift in ((ta, 1), (tb, 0)):
        for i in range(4):
            setm(tt, k(i), date=f"{int(tt['old']['rows'][k(i)]['date'][:2]) + 5 + shift}/{tt['old']['rows'][k(i)]['date'][3:]}",
                 qty=str(int(tt["old"]["rows"][k(i)]["qty"]) + 2 - i % 2),
                 dur=f"{int(tt['old']['rows'][k(i)]['dur'].split()[0]) + 5:02d} ngày")
    for tt in (ta, tb):
        tt["opts"] = {"old": {"rules": "grid"}, "new": {"rules": "grid"}}

    doc = dict(
        pre=parties("HỢP ĐỒNG CUNG CẤP THIẾT BỊ CÔNG TRÌNH CẤP NƯỚC", "33/2026/HĐCC",
                    "Công ty Cấp nước Sạch Miền Trung, đại diện: Ông Hồ Văn Thắng",
                    "Công ty Cổ phần Thiết bị Công nghiệp Á Châu, đại diện: Bà Vũ Thị Lan", "Đà Nẵng"),
        post=SIG,
        arts={
            "object": A("object", "Hàng hóa cung cấp",
                        ("c", "Bên B cung cấp cho Bên A các thiết bị, vật tư kèm theo hồ sơ chất lượng gốc theo bảng báo giá dưới đây."),
                        ("cap", "Bảng báo giá thiết bị (đơn vị: đồng, đã gồm lắp đặt)"), ("tbl", "quote"),
                        ("c", "Giá chào có hiệu lực <<60|30>> ngày kể từ ngày <<01/03/2026|15/03/2026>> và <<được|không được>> điều chỉnh theo tỷ giá.")),
            "disc": A("disc", "Chính sách chiết khấu",
                      ("c", "Bên B áp dụng chiết khấu theo giá trị đơn hàng như sau."),
                      ("cap", "Biểu chiết khấu"), ("tbl", "discount"),
                      ("c", "Hàng bị trả lại do lỗi của Bên B được hoàn tiền theo tỷ lệ âm nêu trong biểu.")),
            "delivery": A("delivery", "Giao hàng và lắp đặt",
                          ("c", "Bên B giao hàng tại các trạm theo lịch dưới đây và hoàn thành lắp đặt trong thời gian quy định."),
                          ("cap", "Lịch giao hàng khu vực phía Đông"), ("tbl", "terms_east"),
                          ("cap", "Lịch giao hàng khu vực phía Tây"), ("tbl", "terms_west"),
                          ("c", "Mọi chi phí vận chuyển đến chân công trình do Bên B chịu.")),
            "adjust": A("adjust", "Điều chỉnh giá",
                        ("c", "Giá được điều chỉnh khi chỉ số giá nguyên liệu thay đổi quá 5% so với thời điểm ký hợp đồng."),
                        ("c", "Việc điều chỉnh được thực hiện bằng phụ lục hợp đồng.")),
            "secret": std("secret"),
            "penalty": std("penalty"), "force": std("force"), "dispute": std("dispute"), "general": std("general"),
        },
        order={"old": ["object", "disc", "delivery", "secret", "penalty", "force", "dispute", "general"],
               "new": ["object", "adjust", "disc", "delivery", "penalty", "force", "dispute", "general"]})
    tt = T("Liberation Sans Narrow", 8.2, 1.0, "zebra", pad=3, vpad=2.2, head_fill=(.85, .88, .93), ralign=True)
    old_st = S("Liberation Sans Narrow", 9.8, 1.0, (36, 36, 44, 40), page=A4L, gap=3.5,
               head=("HỢP ĐỒNG CUNG CẤP THIẾT BỊ - 33/2026/HĐCC", "Công ty Cổ phần Thiết bị Công nghiệp Á Châu"),
               foot="- {p} -", foot_align="c", t=tt)
    new_st = dict(old_st)
    return dict(slug="bao-gia-thiet-bi-13-cot", doc=doc, tables=[q, disc, ta, tb], style=(old_st, new_st),
                min_ratio=.5,
                blurb=">50% of body cells change: 13-column quote table (price/amount/VAT/total/qty/currency/days), added warranty column, reordered/added/deleted rows, negative amounts, near-duplicate delivery tables, fully rewritten discount table, line pitch 1.0.",
                notes=["Row identity = row key; 'TB..' codes are unchanged for surviving rows, so the oracle treats value changes as cell edits (not delete+add).",
                       "Percent / currency / negative / date / duration edits are all counted as numeric or text per gen_pairs.change_kind.",
                       "Column 'warranty' added with values (all rows) -> 'added' cells; column 'brand' dropped -> 'deleted' cells."])


# ---------------------------------------------------------------- 44: structure-only #2, 48-row table, no id column
def pair44():
    rng = random.Random(SEED + 44)
    tasks = ["Kiểm tra áp suất", "Vệ sinh bộ lọc", "Thay dầu bôi trơn", "Kiểm tra cách điện", "Siết bu lông", "Hiệu chỉnh cảm biến"]
    systems = ["Trạm bơm số 1", "Trạm bơm số 2", "Tủ điện chính", "Hệ thống PCCC", "Máy phát dự phòng", "Bể điều hòa"]
    recs = []
    for i in range(48):
        recs.append((f"{1 + (i * 2) % 28:02d}/{1 + i // 16:02d}/2026",
                     systems[i % 6], tasks[(i * 5) % 6], "lần", str(1 + i % 3), f"{0.5 + (i % 5) * .5:.1f}".replace(".", ","),
                     ["Tổ 1", "Tổ 2", "Tổ 3"][i % 3], "Đạt" if i % 7 else "Cần xử lý", "" if i % 4 else "Theo dõi thêm"))
    spec = [("date", "Ngày", 10), ("sys", "Hệ thống", 17), ("task", "Công việc", 20), ("unit", "ĐVT", 6), ("qty", "SL", 5),
            ("hours", "Giờ công", 8), ("team", "Tổ thực hiện", 11), ("status", "Kết quả", 11), ("note", "Ghi chú", 16)]
    log = mk("log", spec, recs, opts={"old": {"rules": "hrule"}, "new": {"rules": "hrule"}})
    order = log["new"]["order"][:]
    # reorder: reverse the middle block and move some rows
    mid = order[10:30][::-1]
    neworder(log, order[:10] + mid + order[30:])
    moverow(log, "r41", 3)
    moverow(log, "r02", 40)
    addrow(log, "n01", {}, at=20)                         # empty row
    newcols(log, "date sys task team unit qty hours status note extra", extra=("Phê duyệt", 10, ""))
    newcols(log, "extra date sys task team unit qty hours status note")
    log["hdr"] = {"old": None, "new": group_header({"unit": "Khối lượng", "qty": "Khối lượng", "hours": "Khối lượng"}, 3)}
    probe(log, ("r05", "task"), ("r20", "sys"))
    log["page_rows"]["new"] = {17, 33}

    contacts = mk("contacts", [("role", "Vai trò", 24), ("name", "Họ tên", 24), ("phone", "Điện thoại", 18), ("mail", "Thư điện tử", 34)], [
        ("Quản lý hợp đồng", "Nguyễn Hữu Phước", "0912 345 678", "phuoc@tramnuoc.vn"),
        ("Kỹ thuật trưởng", "Lê Quang Dũng", "0903 222 114", "dung@baotri.vn"),
        ("Điều phối", "Trần Thị Bích", "0988 760 021", "bich@baotri.vn"),
        ("Điều phối", "Trần Thị Bích", "0988 760 021", "bich@baotri.vn"),
        ("Kế toán", "Phạm Văn Sơn", "0977 541 909", "son@tramnuoc.vn")],
        opts={"old": {"rules": "none"}, "new": {"rules": "grid"}})
    neworder(contacts, ["r04", "r00", "r01", "r02", "r03"])
    rates = mk("rates", [("level", "Bậc thợ", 20), ("hour", "Đơn giá giờ công", 24), ("ot", "Hệ số làm thêm", 20), ("night", "Phụ cấp đêm", 22)], [
        ("Bậc 3/7", "95.000", "1,5", "20%"), ("Bậc 4/7", "115.000", "1,5", "20%"), ("Bậc 5/7", "140.000", "1,5", "25%"),
        ("Kỹ sư", "210.000", "1,3", "25%")],
        opts={"old": {"rules": "zebra"}, "new": {"rules": "none"}})
    newcols(rates, "level night ot hour")

    doc = dict(
        pre=parties("HỢP ĐỒNG BẢO TRÌ HỆ THỐNG TRẠM BƠM", "19/2026/HĐBT",
                    "Công ty TNHH Một thành viên Cấp thoát nước Hạ Long, đại diện: Ông Bùi Văn Khánh",
                    "Công ty TNHH Dịch vụ Kỹ thuật Hải Đăng, đại diện: Ông Ngô Minh Tuấn", "Quảng Ninh"),
        post=SIG,
        arts={
            "scope": A("scope", "Phạm vi bảo trì",
                       ("c", "Bên B thực hiện bảo trì định kỳ các trạm bơm, tủ điện và hệ thống phòng cháy chữa cháy do Bên A quản lý."),
                       ("c", "Bên B báo cáo kết quả sau mỗi đợt bảo trì trong vòng 02 ngày làm việc.")),
            "contacts": A("contacts", "Đầu mối liên hệ",
                          ("c", "Các đầu mối liên hệ của hai bên được ghi nhận như sau."),
                          ("cap", "Danh bạ đầu mối"), ("tbl", "contacts")),
            "log": A("log", "Nhật ký thực hiện",
                     ("c", "Mỗi đợt bảo trì được ghi vào nhật ký theo mẫu dưới đây và có chữ ký xác nhận của đại diện Bên A."),
                     ("cap", "Nhật ký bảo trì quý I/2026"), V(("tbl", "log"), None),
                     ("c", "Nhật ký là căn cứ để nghiệm thu và thanh toán.")),
            "rates": A("rates", "Đơn giá nhân công",
                       ("c", "Đơn giá giờ công áp dụng cho các công việc phát sinh ngoài kế hoạch như sau."),
                       ("cap", "Bảng đơn giá nhân công"), ("tbl", "rates")),
            "report": A("report", "Báo cáo và nghiệm thu",
                        ("c", "Bên B nộp báo cáo quý trước ngày 10 của tháng đầu quý kế tiếp."),
                        V(None, ("cap", "Nhật ký bảo trì quý I/2026")), V(None, ("tbl", "log")),
                        ("c", "Bên A nghiệm thu trong vòng 07 ngày kể từ ngày nhận báo cáo.")),
            "safety": std("safety"), "force": std("force"), "secret": std("secret"),
            "dispute": std("dispute"), "general": std("general"),
        },
        order={"old": ["scope", "contacts", "log", "rates", "report", "safety", "force", "secret", "dispute", "general"],
               "new": ["scope", "rates", "contacts", "report", "safety", "secret", "force", "dispute", "general"]})
    # log article deleted in NEW; the table moves into 'report'
    old_t = T("DejaVu Serif", 8.8, 1.5, "hrule", pad=4, vpad=3, head_fill=None)
    new_t = T("DejaVu Serif", 8.8, 1.15, "hrule", pad=4, vpad=2.6, head_fill=None)
    old_st = S("DejaVu Serif", 10, 1.6, (62, 58, 66, 62), gap=6, head=("HỢP ĐỒNG BẢO TRÌ TRẠM BƠM", "Số 19/2026/HĐBT"),
               foot="Trang {p}/{n}", foot_align="c", t=old_t)
    new_st = S("DejaVu Serif", 10.4, 1.3, (62, 58, 66, 62), gap=6, head=("HỢP ĐỒNG BẢO TRÌ TRẠM BƠM", "Số 19/2026/HĐBT"),
               foot="Trang {p}/{n}", foot_align="c", t=new_t)
    return dict(slug="bao-tri-tram-bom-cau-truc", doc=doc, tables=[log, contacts, rates], style=(old_st, new_st),
                structure_only=True,
                blurb="STRUCTURE ONLY #2: 48-row no-id log table with duplicate labels moved from its own article to 'Báo cáo', rows reordered/moved, empty row + empty column added, columns reordered, 1->3-row grouped header, borderless<->grid<->zebra variants, font/pitch change causing repagination, articles deleted-by-merge/renumbered.",
                notes=["Zero expected_changes. The deleted article 'Nhật ký thực hiện' only contained prose + the table that is moved; table id 'log' persists.",
                       "Duplicate rows: contacts r02/r03 identical on both sides; identity is the row key. The engine cannot tell which of the two identical rows moved - a genuine ambiguity for alignment, not for values.",
                       "Log rows have repeating (system, task) pairs; only the date column plus team disambiguates.",
                       "Empty added row 'n01' / empty added column 'extra' produce no value cells."])


# ---------------------------------------------------------------- 45: long multi-line cells, borderless, merged/split groups
def pair45():
    spec = [("grp", "Nhóm", 12), ("item", "Hạng mục", 18), ("req", "Yêu cầu kỹ thuật", 46), ("std", "Tiêu chuẩn", 14), ("note", "Ghi chú", 16)]
    long = {
        "Khung xe": "Khung gầm thép cường độ cao, giới hạn chảy tối thiểu 355 MPa, mối hàn kiểm tra không phá hủy 100%. Sơn chống gỉ hai lớp, tổng chiều dày màng sơn không nhỏ hơn 80 micromet. Tuổi thọ thiết kế 15 năm.",
        "Động cơ": "Động cơ diesel bốn kỳ, công suất định mức 180 kW tại 2200 vòng/phút, đạt tiêu chuẩn khí thải Euro 5. Mức tiêu hao nhiên liệu không lớn hơn 210 g/kWh. Nhà thầu không được thay thế bằng động cơ tái chế.",
        "Hộp số": "Hộp số tự động sáu cấp, có chế độ khóa biến mô. Nhiệt độ dầu làm việc tối đa 110 độ C. Bảo hành tối thiểu 36 tháng hoặc 100.000 km tùy điều kiện nào đến trước.",
        "Phanh": "Hệ thống phanh khí nén hai mạch độc lập có ABS. Quãng đường phanh ở tốc độ 60 km/h trên mặt đường khô không quá 24 mét.",
        "Cabin": "Cabin có điều hòa hai chiều, ghế tài xế giảm chấn khí nén. Độ ồn trong cabin ở tốc độ không tải không lớn hơn 72 dB(A).",
        "Thùng xe": "Thùng xe bằng thép không gỉ SUS304 dày tối thiểu 3 mm, dung tích 12 mét khối, có nắp đậy kín nước và thiết bị nâng hạ thủy lực tải trọng 6 tấn.",
        "Điện": "Hệ thống điện 24 V, ắc quy 2 x 100 Ah. Đèn chiếu sáng LED đạt cấp bảo vệ IP67.",
        "An toàn": "Trang bị camera lùi, cảm biến va chạm và hệ thống giám sát hành trình truyền dữ liệu về trung tâm. Nhà thầu có thể tháo thiết bị giám sát khi vận hành thử.",
        "Đào tạo": "Đào tạo vận hành cho tối đa 12 học viên trong 05 ngày làm việc tại cơ sở của Bên A. Tài liệu bằng tiếng Việt.",
        "Bảo hành": "Bảo hành toàn xe 24 tháng. Thời gian khắc phục sự cố tại hiện trường không quá 48 giờ kể từ khi nhận thông báo.",
        "Phụ tùng": "Cung cấp bộ phụ tùng hao mòn cho 12 tháng đầu, gồm lọc dầu, lọc gió, má phanh và dây đai.",
        "Hồ sơ": "Hồ sơ gồm chứng nhận xuất xưởng, chứng nhận kiểm định, hướng dẫn vận hành và sổ bảo dưỡng bằng tiếng Việt.",
    }
    stds = ["TCVN 8785", "Euro 5", "ISO 4413", "TCVN 6529", "QCVN 09", "SUS304", "IEC 60529", "ISO 39001", "—", "—", "—", "—"]
    groups = ["Cơ khí", "", "", "An toàn", "", "Thân xe", "", "", "Dịch vụ", "", "", ""]
    recs = []
    for i, (nm, txt) in enumerate(long.items()):
        recs.append((groups[i], nm, txt, stds[i], "" if i % 3 else "Bắt buộc"))
    sp = mk("spec", spec, recs, opts={"old": {"rules": "none"}, "new": {"rules": "none"}})
    # merged group labels: vertical merge on OLD only (anchor holds label; covered cells empty already)
    span(sp, "old", "r00", "grp", h=3)
    span(sp, "old", "r03", "grp", h=2)
    span(sp, "old", "r05", "grp", h=3)
    span(sp, "old", "r08", "grp", h=4)
    # NEW: partial split: last group unmerged, first group merged one row shorter
    span(sp, "new", "r00", "grp", h=2)
    span(sp, "new", "r03", "grp", h=2)
    span(sp, "new", "r05", "grp", h=3)
    # --- value edits inside long cells
    r = sp["new"]["rows"]
    setc(sp, "r00", "req", r["r00"]["req"].replace("355 MPa", "420 MPa").replace("100%", "50%").replace("80 micromet", "100 micromet"))
    setc(sp, "r01", "req", r["r01"]["req"].replace("180 kW", "200 kW").replace("210 g/kWh", "198 g/kWh").replace("không được", "được"))
    setc(sp, "r02", "req", r["r02"]["req"].replace("sáu cấp", "tám cấp").replace("36 tháng", "48 tháng"))
    setc(sp, "r03", "req", r["r03"]["req"].replace("24 mét", "21 mét"))
    setc(sp, "r07", "req", r["r07"]["req"].replace("có thể", "không được"))
    setc(sp, "r08", "req", r["r08"]["req"].replace("12 học viên trong 05 ngày", "15 học viên trong 07 ngày"))
    setc(sp, "r09", "req", r["r09"]["req"].replace("24 tháng", "36 tháng").replace("48 giờ", "24 giờ"))
    setc(sp, "r01", "note", "Bắt buộc")           # fill empty
    setc(sp, "r03", "note", "")                   # clear
    setc(sp, "r11", "std", "TCVN 5949")           # text fill
    setc(sp, "r05", "std", "SUS316")
    delrow(sp, "r06")
    addrow(sp, "n01", dict(grp="", item="Chống ồn", req="Cách âm khoang động cơ bằng bông khoáng mật độ 80 kg/m3, giảm tối thiểu 6 dB(A) so với cấu hình tiêu chuẩn.",
                           std="ISO 3744", note="Tùy chọn"), at=6)
    moverow(sp, "r10", 11)
    probe(sp, ("r05", "item"), ("r09", "item"))

    acc = mk("accept", [("test", "Phép thử", 24), ("method", "Phương pháp", 30), ("crit", "Tiêu chí đạt", 28), ("freq", "Tần suất", 12), ("who", "Bên thực hiện", 14)], [
        ("Thử tải thùng xe", "Nâng tải 6 tấn lặp lại 10 chu kỳ, đo độ biến dạng sau mỗi chu kỳ.", "Biến dạng dư không quá 2 mm.\nKhông rò rỉ dầu thủy lực.", "Mỗi xe", "Bên B"),
        ("Thử phanh", "Phanh gấp từ 60 km/h trên đường thử khô.", "Quãng phanh không quá 24 mét.\nKhông lệch hướng quá 0,5 mét.", "Mỗi xe", "Hai bên"),
        ("Thử khí thải", "Đo bằng thiết bị phân tích khí cầm tay.", "Đạt giới hạn Euro 5.", "Mẫu 10%", "Trung tâm đăng kiểm"),
        ("Thử độ ồn", "Đo tại vị trí tai tài xế.", "Không quá 72 dB(A).", "Mẫu 10%", "Bên B"),
        ("Chạy thử liên tục", "Vận hành thực tế trong điều kiện tải 80%.", "Không sự cố trong 08 giờ liên tục.", "Mỗi xe", "Hai bên"),
        ("Kiểm tra hồ sơ", "Đối chiếu danh mục hồ sơ.", "Đầy đủ theo Phụ lục.", "Mỗi xe", "Bên A")],
        opts={"old": {"rules": "hrule"}, "new": {"rules": "zebra"}})
    setm(acc, "r01", crit="Quãng phanh không quá 21 mét.\nKhông lệch hướng quá 0,3 mét.")
    setm(acc, "r04", crit="Không sự cố trong 12 giờ liên tục.", method="Vận hành thực tế trong điều kiện tải 100%.")
    setc(acc, "r03", "freq", "Mỗi xe")
    setc(acc, "r05", "who", "")
    delrow(acc, "r02")
    probe(acc, ("r00", "test"))

    pen = mk("penalty", [("viol", "Hành vi vi phạm", 38), ("rate", "Mức phạt", 16), ("max", "Mức tối đa (đồng)", 22), ("note", "Ghi chú", 24)], [
        ("Giao xe chậm so với tiến độ", "0,1%/ngày", "50.000.000", "Tính trên giá trị xe chậm giao"),
        ("Không đạt tiêu chí nghiệm thu lần đầu", "2%", "30.000.000", ""),
        ("Chậm khắc phục lỗi bảo hành", "0,05%/ngày", "20.000.000", "Sau 48 giờ"),
        ("Cung cấp sai thông số kỹ thuật", "5%", "100.000.000", "Bên A có quyền từ chối nhận xe")],
        opts={"old": {"rules": "none"}, "new": {"rules": "none"}})
    setm(pen, "r00", rate="0,2%/ngày", max="80.000.000")
    setm(pen, "r02", rate="0,1%/ngày")
    setc(pen, "r01", "note", "Hai bên lập biên bản")
    setc(pen, "r03", "note", "")

    doc = dict(
        pre=parties("HỢP ĐỒNG MUA SẮM XE CHUYÊN DÙNG THU GOM", "08/2026/HĐMS",
                    "Công ty Môi trường Đô thị Cần Thơ, đại diện: Ông Nguyễn Thanh Liêm",
                    "Công ty TNHH Ô tô Chuyên dụng Đại Nam, đại diện: Ông Phan Hoàng Anh", "Cần Thơ"),
        post=SIG,
        arts={
            "object": A("object", "Hàng hóa và yêu cầu kỹ thuật",
                        ("c", "Bên B cung cấp 06 xe chuyên dùng thu gom rác thải sinh hoạt đáp ứng các yêu cầu kỹ thuật dưới đây."),
                        ("cap", "Bảng yêu cầu kỹ thuật"), ("tbl", "spec"),
                        ("c", "Mọi sai khác so với bảng yêu cầu phải được Bên A chấp thuận bằng văn bản trước khi giao hàng.")),
            "accept": A("accept", "Nghiệm thu",
                        ("c", "Việc nghiệm thu từng xe gồm các phép thử sau."),
                        ("cap", "Bảng phép thử nghiệm thu"), ("tbl", "accept"),
                        ("c", "Xe chỉ được tiếp nhận khi tất cả phép thử đạt.")),
            "penalty": A("penalty", "Phạt vi phạm",
                         ("c", "Các mức phạt được áp dụng như sau."), ("cap", "Biểu mức phạt"), ("tbl", "penalty")),
            "training": A("training", "Đào tạo chuyển giao",
                          ("c", "Bên B đào tạo vận hành và bảo dưỡng cơ bản cho cán bộ của Bên A.")),
            "warranty": A("warranty", "Bảo hành",
                          ("c", "Thời gian bảo hành theo bảng yêu cầu kỹ thuật, tính từ ngày ký biên bản nghiệm thu."),
                          V(("c", "Bên B bảo hành tại nơi sử dụng xe."), ("c", "Bên B bảo hành tại cơ sở của Bên A hoặc tại xưởng được Bên A chấp thuận."))),
            "force": std("force"), "dispute": std("dispute"), "general": std("general"),
        },
        order={"old": ["object", "accept", "penalty", "training", "warranty", "force", "dispute", "general"],
               "new": ["object", "accept", "warranty", "penalty", "force", "dispute", "general"]})
    tt = T("Liberation Sans", 9, 1.3, "none", pad=5, vpad=4, head_fill=None)
    old_st = S("Liberation Sans", 10.5, 1.3, (64, 64, 70, 66), head=("HỢP ĐỒNG MUA SẮM XE CHUYÊN DÙNG", "08/2026/HĐMS"), foot="Trang {p} / {n}", t=tt)
    new_st = S("Liberation Sans", 10.5, 1.3, (64, 64, 70, 66), head=("HỢP ĐỒNG MUA SẮM XE CHUYÊN DÙNG", "08/2026/HĐMS"), foot="Trang {p} / {n}", t=tt)
    return dict(slug="xe-chuyen-dung-cell-dai", doc=doc, tables=[sp, acc, pen], style=(old_st, new_st),
                blurb="Long multi-line cells (4-6 lines) with embedded numerics and negation flips, borderless tables with NO id column, vertically merged group cells that are partly split in NEW, empty cells filled/cleared, row added/deleted/moved, articles reordered/deleted.",
                notes=["Edits inside long cells are scored as ONE text cell change each (whole cell value), not per number inside.",
                       "Vertical group-label merge: anchor holds label, covered cells ''. NEW splits two groups (rows r03/r08..): covered cells stay '' so no value changes from the split itself.",
                       "'không được'->'được' and 'có thể'->'không được' are text changes (negations flipped).",
                       "Article 'Đào tạo chuyển giao' (no tables) is deleted; 'Bảo hành' moved before 'Phạt vi phạm' and clause 2 reworded."])


# ---------------------------------------------------------------- 46: >50% change + whole-table replacement
def pair46():
    rng = random.Random(SEED + 46)
    names = ["Gạo thơm ST25", "Gạo tám xoan", "Gạo nếp cái hoa vàng", "Đậu xanh", "Đậu nành", "Lạc nhân", "Mè đen", "Hạt điều rang",
             "Cà phê nhân Robusta", "Cà phê nhân Arabica", "Hồ tiêu đen", "Hồ tiêu sọ", "Gừng khô", "Quế thanh", "Hoa hồi", "Nghệ bột"]
    recs = []
    for i, nm in enumerate(names):
        qty = rng.randrange(2, 80)
        price = rng.randrange(18, 260) * 1000
        recs.append((str(i + 1), nm, f"LH-{rng.randrange(100, 999)}", str(qty), money(price), money(qty * price)))
    goods = mk("goods", [("stt", "STT", 5), ("item", "Mặt hàng", 24), ("lot", "Lô hàng", 12), ("qty", "Khối lượng (tấn)", 14),
                          ("price", "Đơn giá (đồng/kg)", 18), ("amount", "Thành tiền (nghìn đồng)", 22)], recs,
               opts={"old": {"ralign": True}, "new": {"ralign": True}})
    for i in range(len(names)):
        kk = k(i)
        row = goods["new"]["rows"][kk]
        qty = int(num(row["qty"])) + (3 if i % 2 else -1)
        price = int(num(row["price"]) * (1.12 if i % 3 else 0.88) / 1000) * 1000
        if price == int(num(row["price"])):
            price += 1000
        setm(goods, kk, qty=str(qty), price=money(price), amount=money(qty * price))
        if i % 3 == 0:
            setc(goods, kk, "item", row["item"] + (" loại 1" if i % 2 == 0 else " xuất khẩu"))
        if i % 4 == 0:
            setc(goods, kk, "lot", f"LH-{rng.randrange(100, 999)}")
    newcols(goods, "stt item qty price amount origin cur",
            origin=("Xuất xứ", 14, {k(i): ["Đắk Lắk", "Gia Lai", "An Giang", "Bình Phước"][i % 4] for i in range(len(names))}),
            cur=("Tiền tệ", 9, "USD"))
    setc(goods, "r09", "price", "(2.400)")
    delrow(goods, "r03", "r11")
    addrow(goods, "n01", dict(stt="17", item="Ớt bột", qty="6", price="95.000", amount="570.000", origin="Lào Cai", cur="VND"), at=3)
    probe_cell = ("r07", "item")
    probe(goods, probe_cell)

    sched = mk("schedule", [("batch", "Lô giao", 16), ("date", "Ngày giao", 18), ("port", "Cảng xuất", 28), ("qty", "Khối lượng (tấn)", 18)], [
        ("Lô 1", "15/07/2026", "Cát Lái", "120"), ("Lô 2", "30/07/2026", "Hải Phòng", "95"),
        ("Lô 3", "20/08/2026", "Cát Lái", "140")], opts={"old": {"rules": "grid"}, "new": {"rules": "grid"}})
    sched2 = mk("schedule_v2", [("batch", "Đợt", 14), ("window", "Khoảng thời gian", 26), ("incoterm", "Điều kiện", 16),
                                 ("port", "Cảng đến", 24), ("demurrage", "Phạt lưu tàu (USD/ngày)", 20)], [
        ("Đợt A", "01/08/2026 - 10/08/2026", "FOB", "Rotterdam", "4.500"),
        ("Đợt B", "25/08/2026 - 05/09/2026", "CIF", "Hamburg", "(3.800)"),
        ("Đợt C", "15/09/2026 - 25/09/2026", "FOB", "Antwerp", "5.200"),
        ("Đợt D", "10/10/2026 - 20/10/2026", "CFR", "Rotterdam", "4.500")],
        opts={"old": {"rules": "grid"}, "new": {"rules": "grid"}})
    sched["new"] = {"columns": [], "rows": {}, "order": []}
    sched2["old"] = {"columns": [], "rows": {}, "order": []}

    pen = mk("penalty", [("event", "Sự kiện", 34), ("pct", "Tỷ lệ phạt", 14), ("base", "Căn cứ tính", 28), ("limit", "Giới hạn", 18)], [
        ("Giao hàng chậm quá 10 ngày", "0,5%", "Giá trị lô hàng chậm", "8% giá trị lô"),
        ("Chất lượng không đạt", "2%", "Giá trị lô hàng lỗi", "10% giá trị lô"),
        ("Thiếu khối lượng quá 1%", "100%", "Phần thiếu", "Không giới hạn"),
        ("Hủy hợp đồng đơn phương", "15%", "Giá trị hợp đồng còn lại", "Không giới hạn")],
        opts={"old": {"rules": "hrule"}, "new": {"rules": "hrule"}})
    for i, (a, b, c, d) in enumerate([("1,0%", "Giá trị lô hàng chậm giao", "10% giá trị hợp đồng", "x"),
                                       ("3%", "Giá trị lô hàng bị trả lại", "12% giá trị lô", "x"),
                                       ("120%", "Phần thiếu và chi phí vận chuyển", "Không giới hạn", "x"),
                                       ("20%", "Giá trị hợp đồng", "25% giá trị hợp đồng", "x")]):
        upd(pen, k(i), pct=a, base=b, limit=c)
        if i == 0:
            setc(pen, k(i), "event", "Giao hàng chậm quá 07 ngày")
        if i == 1:
            setc(pen, k(i), "event", "Chất lượng không đạt tiêu chuẩn xuất khẩu")

    bank = mk("bank", [("field", "Thông tin", 28), ("value", "Nội dung", 72)], [
        ("Tên tài khoản", "Công ty Cổ phần Nông sản Tây Nguyên"), ("Số tài khoản", "0071 0012 3456 7"),
        ("Ngân hàng", "Vietcombank - Chi nhánh Buôn Ma Thuột"), ("Mã SWIFT", "BFTVVNVX")],
        opts={"old": {"rules": "grid"}, "new": {"rules": "grid"}})
    probe(bank, ("r02", "value"))

    doc = dict(
        pre=parties("HỢP ĐỒNG MUA BÁN NÔNG SẢN XUẤT KHẨU", "21/2026/HĐXK",
                    "Công ty TNHH Thương mại Quốc tế Âu Việt, đại diện: Ông Đinh Công Thành",
                    "Công ty Cổ phần Nông sản Tây Nguyên, đại diện: Bà Nguyễn Thị Hoa", "Thành phố Hồ Chí Minh"),
        post=SIG,
        arts={
            "goods": A("goods", "Hàng hóa, số lượng và giá",
                       ("c", "Bên B bán và Bên A mua các mặt hàng nông sản sau, giá theo điều kiện giao tại kho Bên B."),
                       ("cap", "Bảng hàng hóa"), ("tbl", "goods"),
                       ("c", "Sai lệch khối lượng giao so với hợp đồng cho phép <<±3|±1>>%.")),
            "deliver": A("deliver", "Lịch giao hàng",
                         ("c", "Hàng được giao theo từng lô như sau."),
                         V(("cap", "Lịch giao hàng nội địa"), ("cap", "Lịch giao hàng quốc tế")),
                         V(("tbl", "schedule"), ("tbl", "schedule_v2")),
                         ("c", "Bên B thông báo cho Bên A <<03|05>> ngày trước mỗi lô.")),
            "pay": A("pay", "Thanh toán",
                     ("c", "Thanh toán bằng chuyển khoản vào tài khoản sau của Bên B."),
                     ("cap", "Thông tin tài khoản"), ("tbl", "bank"),
                     ("c", "Phí ngân hàng bên nào phát sinh bên đó chịu.")),
            "pen": A("pen", "Phạt vi phạm",
                     ("c", "Mức phạt áp dụng theo biểu dưới đây."), ("cap", "Biểu mức phạt"), ("tbl", "penalty"),
                     ("c", "Phạt vi phạm không loại trừ quyền yêu cầu bồi thường thiệt hại.")),
            "terminate": std("terminate"), "secret": std("secret"), "dispute": std("dispute"), "general": std("general"),
        },
        order={"old": ["goods", "deliver", "pay", "pen", "terminate", "secret", "dispute", "general"],
               "new": ["goods", "deliver", "pen", "pay", "terminate", "dispute", "general"]})
    tt = T("DejaVu Sans", 8.6, 1.25, "grid", pad=4.5, vpad=3.2, head_fill=(.9, .93, .9), ralign=True)
    old_st = S("DejaVu Sans", 9.6, 1.25, (48, 48, 56, 52), page=A4L, head=("HỢP ĐỒNG MUA BÁN NÔNG SẢN", "21/2026/HĐXK"), foot="Trang {p}/{n}", t=tt)
    new_st = dict(old_st)
    return dict(slug="nong-san-xuat-khau", doc=doc, tables=[goods, sched, sched2, pen, bank], style=(old_st, new_st),
                min_ratio=.5,
                blurb=">50% of cells change: every goods row has qty/price/amount rewritten, columns dropped/added, whole schedule table replaced by a different table, rewritten penalty table; unchanged bank table with probe; negative / USD values.",
                notes=["'schedule' (OLD only) and 'schedule_v2' (NEW only) are distinct logical tables: cells count as deleted/added, not edited.",
                       "'goods' column 'lot' dropped and 'origin','cur' added; with every surviving row repriced the table is >80% changed; identity of rows still by key.",
                       "Table identity ambiguity: a reader could see goods as a replaced table, but the oracle keeps it as one table with column/row edits."])


# ---------------------------------------------------------------- 47: 13 columns, 2-row header, 4 near-duplicate quarter tables
def pair47():
    rng = random.Random(SEED + 47)
    spec = [("date", "Ngày", 8), ("doc", "Số chứng từ", 8.5), ("desc", "Diễn giải", 15), ("party", "Đối tác", 11), ("unit", "ĐVT", 5),
            ("qty", "Số lượng", 6.5), ("price", "Đơn giá", 8.5), ("amount", "Thành tiền", 9.5), ("tax", "Thuế", 5.5),
            ("total", "Tổng", 9.5), ("cur", "Tiền tệ", 5), ("due", "Hạn thanh toán", 8.5), ("note", "Ghi chú", 9)]
    descs = ["Cát vàng", "Đá 1x2", "Xi măng PC40", "Thép phi 16", "Chi phí vận chuyển", "Gạch ống", "Chi phí vận chuyển", "Dầu DO",
             "Nhựa đường", "Chi phí vận chuyển", "Bột đá", "Phụ gia", "Xăng A95", "Vải địa kỹ thuật", "Cọc bê tông", "Ván khuôn gỗ",
             "Giàn giáo cho thuê", "Chi phí cẩu", "Bê tông tươi M250", "Bê tông tươi M300", "Ống cống D600", "Gối cầu", "Dây cáp", "Sơn kẻ đường"]
    units = {"Cát vàng": "m3", "Đá 1x2": "m3", "Xi măng PC40": "tấn", "Thép phi 16": "kg", "Gạch ống": "viên", "Dầu DO": "lít",
             "Nhựa đường": "tấn", "Bột đá": "tấn", "Phụ gia": "kg", "Xăng A95": "lít", "Vải địa kỹ thuật": "m2", "Cọc bê tông": "m",
             "Ván khuôn gỗ": "m2", "Giàn giáo cho thuê": "ngày", "Bê tông tươi M250": "m3", "Bê tông tươi M300": "m3",
             "Ống cống D600": "m", "Gối cầu": "bộ", "Dây cáp": "m", "Sơn kẻ đường": "kg"}
    parties_ = ["Cty Phú Thịnh", "Cty Hòa Bình", "Cty Đại Phát", "Cty An Khang"]
    recs = []
    for i, d in enumerate(descs):
        unit = units.get(d, "chuyến")
        qty = rng.randrange(3, 400)
        price = rng.randrange(5, 900) * 1000
        amt = qty * price
        tax = amt // 10
        recs.append((f"{2 + i}/0{1 + i // 8}/2026".replace("/0", "/0"), f"PC{rng.randrange(1000, 9999)}", d, parties_[i % 4], unit,
                     str(qty), money(price), money(amt), "10%", money(amt + tax), "VND", f"{30 if i % 2 else 45} ngày", ""))
    ledger = mk("ledger", spec, recs, opts={"old": {"ralign": True}, "new": {"ralign": True}},
                hdr={"old": group_header({"qty": "Khối lượng", "price": "Khối lượng", "amount": "Giá trị", "tax": "Giá trị", "total": "Giá trị"}, 2),
                     "new": group_header({"qty": "Khối lượng", "price": "Khối lượng", "amount": "Giá trị", "tax": "Giá trị", "total": "Giá trị"}, 2)})
    for kk in ("r00", "r03", "r07", "r09", "r12", "r15", "r18", "r21"):
        r = ledger["new"]["rows"][kk]
        qty = int(num(r["qty"])) + 5
        price = int(num(r["price"]) / 1000 * 1.05) * 1000
        amt = qty * price
        setm(ledger, kk, qty=str(qty), price=money(price), amount=money(amt), total=money(amt + amt // 10))
    setc(ledger, "r02", "unit", "kg")          # text unit change
    setc(ledger, "r03", "unit", "tấn")
    setc(ledger, "r05", "date", "07/12/2026")
    setc(ledger, "r08", "due", "60 ngày")
    setc(ledger, "r10", "due", "20 ngày")
    setc(ledger, "r11", "cur", "USD")
    setc(ledger, "r13", "price", "(550.000)")
    setc(ledger, "r13", "amount", "(3.300.000)")
    setc(ledger, "r16", "tax", "8%")
    setc(ledger, "r17", "note", "Đã đối chiếu")
    setc(ledger, "r04", "note", "Cần kiểm tra lại")
    delrow(ledger, "r06", "r19")
    addrow(ledger, "n01", dict(date="28/03/2026", doc="PC9999", desc="Chi phí vận chuyển", party="Cty Phú Thịnh", unit="chuyến", qty="4",
                               price="2.500.000", amount="10.000.000", tax="10%", total="11.000.000", cur="VND", due="30 ngày"), at=8)
    moverow(ledger, "r20", 2)
    moverow(ledger, "r01", 15)
    probe(ledger, ("r14", "desc"), ("r22", "desc"))
    ledger["page_rows"]["new"] = {10}

    qspec = [("item", "Khoản mục", 20), ("unit", "ĐVT", 6), ("plan", "Kế hoạch", 10), ("act", "Thực hiện", 10), ("var", "Chênh lệch", 10),
             ("pct", "Tỷ lệ", 7), ("cur", "Tiền tệ", 6), ("date", "Ngày chốt", 10), ("status", "Trạng thái", 11), ("note", "Ghi chú", 14)]
    qt = {}
    for q, base in (("q1", 100), ("q2", 110), ("q3", 120), ("q4", 130)):
        recq = []
        for i, it in enumerate(["Vật liệu chính", "Vật liệu phụ", "Nhân công", "Máy thi công", "Chi phí chung"]):
            plan = (base + 20 * i) * 1_000_000
            act = plan - (i - 2) * 3_000_000 + (1_000_000 if q == "q3" and i == 2 else 0)
            recq.append((it, "đồng", money(plan), money(act), money(act - plan), f"{(act - plan) * 100 / plan:.1f}%".replace(".", ","),
                         "VND", {"q1": "31/03/2026", "q2": "30/06/2026", "q3": "30/09/2026", "q4": "31/12/2026"}[q], "Đã chốt", ""))
        qt[q] = mk(f"quarter_{q}", qspec, recq, opts={"old": {"rules": "box"}, "new": {"rules": "box"}})
    q1, q2, q3, q4 = qt["q1"], qt["q2"], qt["q3"], qt["q4"]
    newcols(q1, "item unit act plan var pct cur date status note")
    setm(q2, "r01", act=money(num(q2["old"]["rows"]["r01"]["act"]) + 4_000_000), var=money(num(q2["old"]["rows"]["r01"]["var"]) + 4_000_000))
    setm(q2, "r03", status="Chờ duyệt", date="05/07/2026")
    setm(q4, "r00", plan="(1.500.000.000)", status="Điều chỉnh")
    setc(q4, "r04", "note", "Bao gồm chi phí dự phòng")
    setc(q4, "r02", "pct", "-2,0%")
    probe(q3, ("r04", "item"))

    doc = dict(
        pre=parties("HỢP ĐỒNG ĐỐI SOÁT VÀ QUYẾT TOÁN CHI PHÍ", "05/2026/ĐS-QT",
                    "Ban Quản lý Dự án Giao thông 4, đại diện: Ông Cao Xuân Lộc",
                    "Liên danh Nhà thầu Thăng Long - Phương Nam, đại diện: Ông Lương Hải Đăng", "Nha Trang"),
        post=SIG,
        arts={
            "ledger": A("ledger", "Sổ chi tiết chi phí",
                        ("c", "Chi phí phát sinh được đối soát theo sổ chi tiết dưới đây, đơn vị tiền tệ ghi tại cột Tiền tệ."),
                        ("cap", "Sổ chi tiết chi phí (đối soát tháng 03/2026)"), ("tbl", "ledger"),
                        ("c", "Số liệu có chênh lệch trên <<02|01>>% phải được giải trình trong vòng <<10|07>> ngày.")),
            "quarter": A("quarter", "Đối chiếu theo quý",
                         ("c", "Kế hoạch và thực hiện được đối chiếu hằng quý theo các biểu sau."),
                         ("cap", "Quý I"), ("tbl", "quarter_q1"), ("cap", "Quý II"), ("tbl", "quarter_q2"),
                         ("cap", "Quý III"), ("tbl", "quarter_q3"), ("cap", "Quý IV"), ("tbl", "quarter_q4"),
                         ("c", "Chênh lệch âm thể hiện phần chi vượt kế hoạch.")),
            "interest": A("interest", "Lãi chậm thanh toán",
                          ("c", "Khoản chậm thanh toán chịu lãi <<0,03|0,05>>%/ngày tính trên số tiền chậm.")),
            "audit": A("audit", "Kiểm toán",
                       ("c", "Bên A có quyền thuê đơn vị kiểm toán độc lập; chi phí kiểm toán do <<Bên A|Bên B>> chịu.")),
            "secret": std("secret"), "dispute": std("dispute"), "general": std("general"),
        },
        order={"old": ["ledger", "quarter", "interest", "secret", "dispute", "general"],
               "new": ["ledger", "quarter", "audit", "interest", "dispute", "general"]})
    tt = T("Liberation Serif", 8.4, 1.15, "hrule", pad=3.2, vpad=2.4, head_fill=None, ralign=True)
    old_st = S("Liberation Serif", 10.2, 1.15, (40, 40, 50, 46), page=A4L, gap=4, head=("ĐỐI SOÁT VÀ QUYẾT TOÁN CHI PHÍ", "Số 05/2026/ĐS-QT"),
               foot="Trang {p}/{n}", t=tt)
    new_t = dict(tt, rules="hrule")
    new_st = S("Liberation Serif", 10.2, 1.15, (40, 40, 50, 46), page=A4L, gap=4, head=("ĐỐI SOÁT VÀ QUYẾT TOÁN CHI PHÍ", "Số 05/2026/ĐS-QT"),
               foot="Trang {p}/{n}", t=new_t)
    return dict(slug="doi-soat-13-cot", doc=doc, tables=[ledger, q1, q2, q3, q4], style=(old_st, new_st),
                blurb="13-column ledger with 2-row grouped repeated header, duplicate labels (Chi phí vận chuyển x4), unit/date/duration/negative/currency edits, rows moved/added/deleted; four near-duplicate quarter tables with different edit mixes (reorder, unchanged, numeric).",
                notes=["Quarter tables share labels and shape; only q1 (column swap), q2 (numeric+text) and q4 (percent/negative/text) are edited, q3 is unchanged except a formatting probe.",
                       "Unit change 'm3'->'kg' style edits are TEXT cells; '(550.000)' negative parentheses counted numeric.",
                       "The percent '-2,0%' in q4 is numeric by change_kind (matches NUMBER regex)."])


# ---------------------------------------------------------------- 48: long multi-article document, tables moved to appendices
def pair48():
    rng = random.Random(SEED + 48)
    works = ["Khảo sát địa chất", "Thiết kế cơ sở", "Thiết kế kỹ thuật", "Thẩm tra thiết kế", "Giám sát thi công", "Thí nghiệm vật liệu",
             "Đo đạc địa hình", "Lập dự toán", "Thẩm định dự toán", "Quản lý dự án", "Tư vấn đấu thầu", "Giám sát môi trường",
             "Quan trắc lún", "Kiểm định chất lượng", "Lập hồ sơ hoàn công", "Đào tạo vận hành", "Chạy thử và bàn giao", "Bảo hiểm công trình",
             "Chi phí đi lại", "Chi phí lưu trú", "Báo cáo giữa kỳ", "Báo cáo cuối kỳ", "Họp tư vấn", "Hỗ trợ kỹ thuật", "Dự phòng phí",
             "Lập báo cáo ĐTM", "In ấn hồ sơ", "Số hóa tài liệu", "Dịch thuật hồ sơ", "Chi phí khác"]
    recs = []
    for i, w in enumerate(works):
        qty = rng.randrange(1, 12)
        price = rng.randrange(4, 160) * 500_000
        recs.append((w, "tháng" if i % 3 == 0 else "gói", str(qty), money(price), money(qty * price), f"{rng.randrange(5, 30)}%"))
    price = mk("price", [("work", "Hạng mục tư vấn", 36), ("unit", "ĐVT", 9), ("qty", "Số lượng", 10), ("price", "Đơn giá (đồng)", 18),
                          ("amount", "Thành tiền (đồng)", 18), ("share", "Tỷ trọng", 9)], recs,
                opts={"old": {"rules": "zebra", "ralign": True}, "new": {"rules": "zebra", "ralign": True}})
    for i in (1, 4, 8, 12, 15, 19, 23, 27):
        kk = k(i)
        r = price["new"]["rows"][kk]
        qty = int(num(r["qty"])) + 1 + i % 3
        p = int(num(r["price"]) * 1.1 / 500_000) * 500_000
        if p == int(num(r["price"])):
            p += 500_000
        setm(price, kk, qty=str(qty), price=money(p), amount=money(qty * p), share=f"{rng.randrange(31, 44)}%")
    setc(price, "r06", "unit", "đợt")
    setc(price, "r10", "work", "Quản lý dự án và điều phối")
    setc(price, "r17", "share", "")
    setc(price, "r20", "share", "7%")
    delrow(price, "r13", "r25")
    addrow(price, "n01", dict(work="Giám sát môi trường", unit="tháng", qty="3", price="12.500.000", amount="37.500.000", share="6%"), at=14)
    moverow(price, "r02", 20)

    staff = mk("staff", [("name", "Họ và tên", 24), ("role", "Chức danh", 24), ("cert", "Chứng chỉ hành nghề", 26), ("years", "Kinh nghiệm", 12), ("rate", "Đơn giá tháng (đồng)", 18)], [
        ("Nguyễn Văn An", "Chủ nhiệm dự án", "Hạng I - CCHN 0123", "18 năm", "78.000.000"),
        ("Trần Quốc Bảo", "Chủ trì thiết kế", "Hạng I - CCHN 0456", "15 năm", "65.000.000"),
        ("Lê Thị Cẩm", "Kỹ sư địa chất", "Hạng II - CCHN 0789", "09 năm", "42.000.000"),
        ("Phạm Đức Dũng", "Giám sát trưởng", "Hạng I - CCHN 1011", "16 năm", "60.000.000"),
        ("Võ Thị Em", "Kỹ sư kinh tế", "Hạng II - CCHN 1213", "08 năm", "38.000.000"),
        ("Hoàng Văn Phúc", "Giám sát điện", "Hạng II - CCHN 1415", "11 năm", "45.000.000")],
        opts={"old": {"rules": "grid"}, "new": {"rules": "grid"}})
    setm(staff, "r02", years="10 năm", rate="46.000.000")
    setm(staff, "r04", role="Kỹ sư dự toán", cert="Hạng I - CCHN 1213")
    delrow(staff, "r05")
    addrow(staff, "n01", dict(name="Đặng Minh Giang", role="Kỹ sư môi trường", cert="Hạng II - CCHN 1617", years="07 năm", rate="(40.000.000)"), at=5)
    probe(staff, ("r00", "role"))

    eq = {}
    for n, base in enumerate((10, 12, 14), 1):
        eq[n] = mk(f"equip_{n}", [("item", "Thiết bị", 30), ("brand", "Hãng", 16), ("qty", "Số lượng", 12), ("cond", "Tình trạng", 18), ("mon", "Thuê/tháng (đồng)", 20)], [
            ("Máy toàn đạc điện tử", "Leica", str(base // 5), "Hiệu chuẩn 2026", "8.500.000"),
            ("Máy thủy bình", "Topcon", str(base // 4), "Hiệu chuẩn 2026", "3.200.000"),
            ("Máy khoan địa chất", "Sakai", "2", "Tốt", "25.000.000"),
            ("Máy nén ba trục", "Controls", "1", "Tốt", "18.000.000"),
            ("Xe bán tải", "Ford", "2", "Mới", "20.000.000"),
            ("Máy tính xách tay", "Dell", str(base), "Mới", "1.500.000")],
            opts={"old": {"rules": "none"}, "new": {"rules": "none"}})
    setm(eq[1], "r02", qty="3", mon="27.500.000")
    setm(eq[3], "r05", qty=str(14 + 2), cond="Đã qua sử dụng")
    setc(eq[3], "r00", "mon", "9.000.000")
    delrow(eq[2], "r03")
    probe(eq[2], ("r04", "item"))

    pay = mk("payment", [("phase", "Giai đoạn", 40), ("pct", "Tỷ lệ", 14), ("due", "Thời hạn", 24), ("cond", "Điều kiện", 22)], [
        ("Tạm ứng", "15%", "Sau ký 07 ngày", "Bảo lãnh tạm ứng"), ("Báo cáo khảo sát", "25%", "Tháng 4/2026", "Nghiệm thu"),
        ("Thiết kế kỹ thuật", "35%", "Tháng 8/2026", "Nghiệm thu"), ("Quyết toán", "25%", "Tháng 12/2026", "Thanh lý")],
        opts={"old": {"rules": "hrule"}, "new": {"rules": "hrule"}})
    sched = mk("milestone", [("task", "Công việc", 36), ("start", "Bắt đầu", 16), ("end", "Kết thúc", 16), ("owner", "Phụ trách", 20), ("pct", "Tỷ lệ", 12)], [
        ("Khảo sát hiện trường", "01/04/2026", "30/04/2026", "Tổ khảo sát", "25%"),
        ("Lập thiết kế cơ sở", "01/05/2026", "30/06/2026", "Tổ thiết kế", "35%"),
        ("Thẩm tra nội bộ", "01/07/2026", "15/07/2026", "Phòng chất lượng", "10%"),
        ("Hoàn thiện hồ sơ", "16/07/2026", "30/08/2026", "Tổ thiết kế", "30%")],
        opts={"old": {"rules": "hrule"}, "new": {"rules": "hrule"}})
    pay["new"] = {"columns": [], "rows": {}, "order": []}
    setm(sched, "r01", end="15/07/2026", pct="30%")
    setm(sched, "r02", start="16/07/2026", end="31/07/2026")
    setm(sched, "r03", start="01/08/2026", end="15/09/2026", owner="Tổ thiết kế và Phòng chất lượng")

    filler = lambda key, title, a, b: A(key, title, ("c", a), ("c", b))
    doc = dict(
        pre=parties("HỢP ĐỒNG TƯ VẤN KHẢO SÁT, THIẾT KẾ VÀ GIÁM SÁT", "44/2026/HĐTV",
                    "Sở Giao thông Vận tải tỉnh Bình Định, đại diện: Ông Ngô Văn Cường",
                    "Công ty Cổ phần Tư vấn Xây dựng Miền Trung, đại diện: Bà Trương Thị Kim", "Quy Nhơn"),
        post=SIG,
        arts={
            "scope": filler("scope", "Nội dung công việc",
                            "Bên B thực hiện khảo sát, lập thiết kế và giám sát thi công đoạn tuyến km12+000 đến km18+500 theo nhiệm vụ do Bên A giao.",
                            "Sản phẩm gồm báo cáo khảo sát, hồ sơ thiết kế kỹ thuật, dự toán và báo cáo giám sát định kỳ, nộp bằng tiếng Việt <<05|07>> bộ giấy và 01 bộ điện tử."),
            "price": A("price", "Giá trị hợp đồng",
                       ("c", "Giá hợp đồng được xác định theo bảng giá dưới đây và là giá trọn gói cho phạm vi công việc đã nêu."),
                       ("cap", "Bảng giá dịch vụ tư vấn"), ("tbl", "price"),
                       ("c", "Giá hợp đồng chưa bao gồm thuế giá trị gia tăng; thuế được tính theo quy định hiện hành.")),
            "pay": A("pay", "Tiến độ thanh toán",
                     ("c", "Bên A thanh toán cho Bên B theo các giai đoạn dưới đây."),
                     ("cap", "Lịch thanh toán"), ("tbl", "payment"),
                     ("c", "Mỗi lần thanh toán Bên B xuất hóa đơn hợp lệ trước <<05|10>> ngày.")),
            "sched": A("sched", "Tiến độ thực hiện",
                       ("c", "Bên B thực hiện công việc theo các mốc sau."),
                       ("cap", "Mốc tiến độ thực hiện"), ("tbl", "milestone"),
                       ("c", "Chậm tiến độ do lỗi của Bên B quá <<15|10>> ngày thì bị phạt theo Điều {ref:penalty}.")),
            "staff": A("staff", "Nhân sự chủ chốt",
                       ("c", "Bên B bố trí nhân sự chủ chốt theo danh sách dưới đây và không thay đổi khi chưa có chấp thuận của Bên A."),
                       V(("cap", "Danh sách nhân sự"), None), V(("tbl", "staff"), None),
                       ("c", "Nhân sự bị thay thế phải có năng lực tương đương hoặc cao hơn.")),
            "equip": A("equip", "Thiết bị phục vụ công việc",
                       ("c", "Bên B huy động thiết bị theo ba lô dưới đây."),
                       V(("cap", "Lô thiết bị 1"), None), V(("tbl", "equip_1"), None),
                       V(("cap", "Lô thiết bị 2"), None), V(("tbl", "equip_2"), None),
                       V(("cap", "Lô thiết bị 3"), None), V(("tbl", "equip_3"), None),
                       ("c", "Thiết bị phải có giấy kiểm định còn hiệu lực.")),
            "quality": filler("quality", "Chất lượng sản phẩm",
                              "Sản phẩm tư vấn phải tuân thủ quy chuẩn, tiêu chuẩn xây dựng hiện hành và quy định của nhà nước.",
                              "Bên A <<có|không có>> quyền yêu cầu Bên B chỉnh sửa sản phẩm không đạt mà không phải trả thêm chi phí."),
            "ip": filler("ip", "Quyền sở hữu sản phẩm",
                         "Quyền sở hữu sản phẩm tư vấn thuộc về Bên A sau khi thanh toán đầy đủ.",
                         "Bên B có quyền sử dụng sản phẩm cho mục đích tham chiếu năng lực sau khi có chấp thuận của Bên A."),
            "insurance": filler("insurance", "Bảo hiểm trách nhiệm nghề nghiệp",
                                "Bên B duy trì bảo hiểm trách nhiệm nghề nghiệp với mức tối thiểu <<2|3>> tỷ đồng trong suốt thời gian hợp đồng.",
                                "Bên B cung cấp bản sao hợp đồng bảo hiểm cho Bên A khi ký hợp đồng."),
            "penalty": std("penalty"), "safety": std("safety"), "force": std("force"), "secret": std("secret"),
            "terminate": std("terminate"), "dispute": std("dispute"), "general": std("general"),
            "app1": A("app1", "Phụ lục I - Danh sách nhân sự chủ chốt",
                      ("c", "Danh sách nhân sự chủ chốt được chuyển từ nội dung hợp đồng sang phụ lục."),
                      ("cap", "Danh sách nhân sự"), ("tbl", "staff")),
            "app2": A("app2", "Phụ lục II - Thiết bị huy động",
                      ("c", "Thiết bị huy động cho dự án được liệt kê theo từng lô."),
                      ("cap", "Lô thiết bị 1"), ("tbl", "equip_1"), ("cap", "Lô thiết bị 2"), ("tbl", "equip_2"),
                      ("cap", "Lô thiết bị 3"), ("tbl", "equip_3")),
            "app3": A("app3", "Phụ lục III - Tiến độ chi tiết",
                      ("c", "Tiến độ chi tiết theo từng hạng mục chính."), ("cap", "Biểu tiến độ chi tiết"), ("tbl", "milestone")),
        },
        order={"old": ["scope", "price", "pay", "sched", "staff", "equip", "quality", "ip", "insurance", "penalty", "safety", "force", "secret", "terminate", "dispute", "general"],
               "new": ["scope", "price", "quality", "sched", "penalty", "insurance", "ip", "force", "terminate", "dispute", "general", "app1", "app2"]})
    # the payment table ('pay' article) is deleted; milestone stays in its article in NEW (app3 unused)
    del doc["arts"]["app3"]
    tt = T("Liberation Sans Narrow", 10, 1.4, "zebra", pad=4.2, vpad=3.5, head_fill=(.86, .9, .88), ralign=True)
    old_st = S("Liberation Sans Narrow", 12, 1.5, (58, 54, 60, 56), gap=7, head=("HỢP ĐỒNG TƯ VẤN KHẢO SÁT, THIẾT KẾ VÀ GIÁM SÁT", "Số 44/2026/HĐTV"),
               foot="Trang {p}/{n}", foot_left="Sở GTVT Bình Định", t=tt)
    new_st = S("Liberation Sans Narrow", 12, 1.5, (58, 54, 60, 56), gap=7, head=("HỢP ĐỒNG TƯ VẤN KHẢO SÁT, THIẾT KẾ VÀ GIÁM SÁT", "Số 44/2026/HĐTV"),
               foot="Trang {p}/{n}", foot_left="Sở GTVT Bình Định", t=tt)
    return dict(slug="tu-van-nhieu-bang", doc=doc, tables=[price, staff, eq[1], eq[2], eq[3], pay, sched], style=(old_st, new_st),
                blurb="Long (target 8-10 page) consultancy contract: staff and 3 near-duplicate equipment tables moved wholesale to new appendices, payment table deleted, milestone table kept, 30-row price table with edits, articles added/deleted/reordered/renumbered, negation flips, no-id tables.",
                notes=["staff/equip_1..3 move from articles 5/6 to appendices (articles 12/13): same logical tables, id unchanged.",
                       "'payment' (OLD only, article 3 deleted) has no NEW counterpart: whole-table deletion; 'milestone' stays (edited dates) but its article renumbers.",
                       "equip_1..3 are near-duplicates (same labels); only a few quantities/prices differ, and equip_2 loses one row.",
                       "Table 'staff' has duplicate-looking CCHN numbers across rows (r04 NEW cert equals old r04 cert 1213 pattern) - identity by key."])


# ------------------------------------------------------------------ driver

BUILDERS = ((41, pair41), (42, pair42), (43, pair43), (44, pair44), (45, pair45), (46, pair46), (47, pair47), (48, pair48))


def emit(number, builder, out_root):
    b = builder()
    doc, tables = b["doc"], {t["id"]: t for t in b["tables"]}
    blocks = {s: resolve(doc, s) for s in SIDES}
    positions = {s: [x[1] for x in blocks[s] if x[0] == "tbl"] for s in SIDES}
    for tid, t in tables.items():
        for s in SIDES:
            assert (tid in positions[s]) == bool(t[s]["order"]), (number, tid, s)
    assert all(t in tables for s in SIDES for t in positions[s])
    oracles = [oracle(t, positions) for t in tables.values()]
    for t, o in zip(tables.values(), oracles, strict=True):
        found = {(c["row"], c["column"]) for c in o["expected_non_changes"] if c["formatting_only"]}
        assert found == set(t["format_only"]), (number, t["id"])
    changes = [c for o in oracles for c in o["expected_changes"]]
    non = [c for o in oracles for c in o["expected_non_changes"]]
    if b.get("structure_only"):
        assert not changes, (number, len(changes))
    ratio = len(changes) / max(1, len(changes) + len(non))
    if b.get("min_ratio"):
        assert ratio > b["min_ratio"], (number, ratio)
    pair = f"{number}-{b['slug']}"
    pdir = out_root / "pairs" / pair
    pdir.mkdir(parents=True, exist_ok=True)
    layout, pages = {}, {}
    for side, st in zip(SIDES, b["style"], strict=True):
        panels, pages[side] = render_pdf(pdir / f"{side}.pdf", blocks[side], tables, side, st)
        layout[side] = panels
    arts = {s: [doc["arts"][a]["title"] for a in doc["order"][s]] for s in SIDES}
    truth = {"schema_version": 1, "pair": pair, "seed": SEED + number, "holdout": True, "split": SPLIT,
             "renderer": "cairo", "description": b["blurb"], "notes": b["notes"],
             "article_order": {s: [f"{i}. {t}" for i, t in enumerate(arts[s], 1)] for s in SIDES},
             "edit_ops": {tid: t["ops"] for tid, t in tables.items()},
             "tables": oracles, "layout": layout}
    (out_root / "ground_truth").mkdir(exist_ok=True)
    (out_root / "ground_truth" / f"{pair}.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    kinds = {kd: sum(1 for c in changes if c["kind"] == kd) for kd in ("numeric", "text", "added", "deleted")}
    print(pair, "pages", pages, "tables", len(tables), "changes", len(changes), kinds, "nonchanges", len(non),
          f"ratio={ratio:.2f}", "maxrows", max(len(t[s]["order"]) for t in tables.values() for s in SIDES),
          "maxcols", max(len(t[s]["columns"]) for t in tables.values() for s in SIDES))
    return pair


def main():
    out = []
    for number, builder in BUILDERS:
        out.append(emit(number, builder, ROOT))
    lines = []
    for pair in out:
        for name in (ROOT / "ground_truth" / f"{pair}.json", ROOT / "pairs" / pair / "old.pdf", ROOT / "pairs" / pair / "new.pdf"):
            lines.append(f"{hashlib.sha256(name.read_bytes()).hexdigest()}  {name.relative_to(ROOT)}")
    (ROOT / "ground_truth" / "synth-holdout2.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
