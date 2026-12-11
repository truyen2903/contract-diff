"""Text-preserving renderer for the fixture HTML subset when Chromium cannot launch."""

from pathlib import Path
import sys
import xml.etree.ElementTree as ET

# The host provides these bindings for the same Python ABI as the project venv.
if Path("/usr/lib/python3/dist-packages").is_dir():
    sys.path.append("/usr/lib/python3/dist-packages")

import cairo
import gi

gi.require_foreign("cairo")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo


WIDTH, HEIGHT = 840, 592.5
LEFT, RIGHT = 41.25, 798.75
PAD = 6.75


def text_layout(ctx, value, width, size, weight=Pango.Weight.NORMAL, italic=False):
    layout = PangoCairo.create_layout(ctx)
    font = Pango.FontDescription.from_string("Liberation Sans")
    font.set_absolute_size(size * Pango.SCALE)
    font.set_weight(weight)
    if italic:
        font.set_style(Pango.Style.ITALIC)
    layout.set_font_description(font)
    layout.set_width(int(width * Pango.SCALE))
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    layout.set_text(value)
    return layout


def cell_text(cell):
    return (cell.text or "") + "".join("\n" + (br.tail or "") for br in cell)


def draw_table(ctx, table, y, page):
    widths = [float(col.get("style").split(":")[1].rstrip("%")) for col in table.findall("./colgroup/col")]
    bounds = [LEFT]
    for width in widths:
        bounds.append(bounds[-1] + (RIGHT - LEFT) * width / sum(widths))
    header = table.findall("./thead/tr")
    rows = header + table.findall("./tbody/tr")
    heights = [18] * len(rows)
    covered = set()
    cells = []
    columns = {}
    for i, row in enumerate(rows):
        j = 0
        for cell in row:
            while (i, j) in covered:
                j += 1
            h, w = int(cell.get("rowspan", "1")), int(cell.get("colspan", "1"))
            for r in range(i, i + h):
                for c in range(j, j + w):
                    covered.add((r, c))
            x0, x1 = bounds[j], bounds[j + w]
            heading = cell.tag == "th"
            italic = cell.get("class") == "emphasis"
            layout = text_layout(ctx, cell_text(cell), x1 - x0 - 2 * PAD, 9.75,
                                 Pango.Weight.BOLD if heading else Pango.Weight.NORMAL, italic)
            if h == 1:
                heights[i] = max(heights[i], layout.get_pixel_size()[1] + 6)
            if heading and cell.get("data-col"):
                columns[cell.get("data-col")] = [x0, x1]
            cells.append((i, h, x0, x1, layout, heading, italic))
            j += w

    tops = [y]
    for height in heights:
        tops.append(tops[-1] + height)
    classes = table.get("class", "").split()
    for i, h, x0, x1, layout, heading, italic in cells:
        rect = (x0, tops[i], x1 - x0, tops[i + h] - tops[i])
        if heading and "plain" not in classes:
            bg = (.91, .94, .90) if "revised" in classes else (.91, .93, .95)
            ctx.set_source_rgb(*bg)
            ctx.rectangle(*rect)
            ctx.fill()
        if "ruled" in classes:
            ctx.set_source_rgb(.80, .83, .87)
            ctx.set_line_width(.45)
            ctx.rectangle(*rect)
            ctx.stroke()
        ctx.set_source_rgb(*((.14, .30, .26) if italic else (.09, .14, .20)))
        ctx.move_to(x0 + PAD, tops[i] + 3)
        PangoCairo.show_layout(ctx, layout)
    return {"table": table.get("data-table"), "page": page, "box": [LEFT, y, RIGHT, tops[-1]],
            "rows": [{"row": row.get("data-row"), "box": [LEFT, tops[i], RIGHT, tops[i + 1]]}
                     for i, row in enumerate(rows) if i >= len(header)],
            "columns": columns, "header_bottom": tops[len(header)]}


def render(html, path):
    doc = ET.fromstring(html.removeprefix("<!doctype html>"))
    panels = []
    with cairo.PDFSurface(str(path), WIDTH, HEIGHT) as pdf:
        pdf.set_metadata(cairo.PDF_METADATA_CREATE_DATE, "2026-12-04T00:00:00Z")
        pdf.set_metadata(cairo.PDF_METADATA_MOD_DATE, "2026-12-04T00:00:00Z")
        ctx = cairo.Context(pdf)
        for page, section in enumerate(doc.findall("./body/section"), 1):
            y = 30
            for element in section:
                tag = element.tag
                if tag == "table":
                    panel = draw_table(ctx, element, y, page)
                    panels.append(panel)
                    y = panel["box"][3] + 8
                    continue
                size = {"h1": 17.25, "h2": 12.75, "h3": 11.25, "p": 10.5, "div": 9}[tag]
                x = RIGHT - 56 if tag == "div" else LEFT
                top = HEIGHT - 27 if tag == "div" else y
                weight = Pango.Weight.BOLD if tag.startswith("h") else Pango.Weight.NORMAL
                layout = text_layout(ctx, element.text, RIGHT - x, size, weight)
                ctx.set_source_rgb(.09, .14, .20)
                ctx.move_to(x, top)
                PangoCairo.show_layout(ctx, layout)
                y += layout.get_pixel_size()[1] + 8
            ctx.show_page()
    return panels
