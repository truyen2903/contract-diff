"""Generate deterministic worker stress pairs without external PDF dependencies."""

import argparse
from pathlib import Path
import random
import sys
import zlib

# Reuse the repository's self-contained PDF and Vietnamese font fixtures.
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from test_pdf_dos_hardening import _assemble_pdf, _make_stream_obj


def write_pdf(path, pages, per_glyph, extra_ops):
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding /ToUnicode 4 0 R >>",
        _make_stream_obj(b"""begincmap
1 begincodespacerange
<00> <FF>
endcodespacerange
1 beginbfrange
<20> <7E> <0020>
endbfrange
5 beginbfchar
<80> <0110>
<81> <0069>
<82> <1EC1>
<83> <0075>
<84> <1EA3>
endbfchar
endcmap""", ""),
    ]
    kids = []
    for lines in pages:
        height = max(792, 25 + 10 * len(lines))
        ops = [b"q Q\n" * (extra_ops // 2), b"BT /F1 5 Tf 10 TL 20 %d Td" % (height - 22)]
        for line in lines:
            encoded = line.replace("Điều", "\x80\x81\x82\x83").replace("Khoản", "Kho\x84n").encode("latin-1")
            if per_glyph:
                ops.extend(b"<%02x> Tj" % code for code in encoded)
            else:
                ops.append(b"<" + encoded.hex().encode() + b"> Tj")
            ops.append(b"T*")
        ops.append(b"ET")
        content_id = len(objects) + 1
        objects.append(_make_stream_obj(zlib.compress(b"\n".join(ops)), "/Filter /FlateDecode"))
        kids.append(len(objects) + 1)
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 %d] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (height, content_id)
        )
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (
        len(kids), b" ".join(b"%d 0 R" % kid for kid in kids),
    )
    path.write_bytes(_assemble_pdf(objects))


def mixed_pages(side, args):
    """Retain 100 pages while varying alignment density, changed entities and table grids independently."""
    rng = random.Random(7246)
    vocab = [
        "acceptance", "account", "assessment", "authority", "building", "certificate",
        "commercial", "compensation", "conditions", "contractor", "delivery", "design",
        "equipment", "exchange", "facilities", "financial", "inspection", "insurance",
        "materials", "obligation", "maintenance", "payment", "procedure", "project",
        "quantity", "reference", "security", "schedule", "services", "supplier",
        "technical", "transport", "verification", "warehouse", "warranty", "workforce",
    ]
    changed = 0
    for page in range(100):
        if page < args.preamble_pages:
            yield [" ".join(rng.choices(vocab, k=14)) for _ in range(args.preamble_lines)]
            continue
        lines = []
        for article in range(page * args.articles // 100, (page + 1) * args.articles // 100):
            title = " ".join(rng.choices(vocab, k=args.title_words))
            lines.append(f"Điều {article + 1}. {title} supply")
            for clause in range(args.clauses):
                words = rng.choices(vocab, k=args.body_words)
                changed += 1
                if side and args.orphan_every and changed % args.orphan_every == 0:
                    continue
                prose = " ".join(words)
                amount = 100 + (changed % 317) + (side * 1000 if changed <= args.semantic_changes else 0)
                entities = f"{amount} USD 20% 15/06/2026"
                if args.dense_entities and clause == 0:
                    entities = " ".join(f"{amount + n} USD" for n in range(args.dense_entities))
                lines.append(f"Khoản {clause + 1}. {prose} {entities}.")
        if args.padding_lines:
            padding_rng = random.Random(page)
            lines.extend(" ".join(padding_rng.choices("abcdefghijklmnopqrstuvwxyz", k=72))
                         for _ in range(args.padding_lines))
        if args.table_rows:
            lines.append("Code | Item | Unit | Qty | Price | Total")
            for row in range(args.table_rows - 1):
                item = " ".join(rng.choices(vocab, k=3))
                price = 200 + row + side
                lines.append(f"P{page:03d}R{row:02d} | {item} | unit | {row + 1} | {price} USD | {(row + 1) * price} USD")
        yield lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--articles", type=int, default=100)
    parser.add_argument("--clauses", type=int, default=10)
    parser.add_argument("--table-rows", type=int, default=20)
    parser.add_argument("--semantic-changes", type=int, default=1000)
    parser.add_argument("--title-words", type=int, default=5)
    parser.add_argument("--body-words", type=int, default=8)
    parser.add_argument("--dense-entities", type=int, default=0, help="Money amounts in the first clause of each article")
    parser.add_argument("--orphan-every", type=int, default=0, help="Skip every Nth clause on the new side")
    parser.add_argument("--padding-lines", type=int, default=0, help="Lines of short words after the clauses on each page")
    parser.add_argument("--preamble-pages", type=int, default=0, help="Replace the first N pages with unnumbered prose")
    parser.add_argument("--preamble-lines", type=int, default=180, help="Prose lines per preamble page")
    parser.add_argument("--identical", action="store_true", help="Keep both sides identical to stress work after alignment")
    parser.add_argument("--per-glyph", action="store_true")
    parser.add_argument("--extra-ops", type=int, default=0, help="Extra graphics state operators per page")
    args = parser.parse_args()
    for side, name in enumerate(("old", "new")):
        write_pdf(
            args.prefix.with_name(f"{args.prefix.name}_{name}.pdf"),
            mixed_pages(0 if args.identical else side, args), args.per_glyph, args.extra_ops,
        )


if __name__ == "__main__":
    main()
