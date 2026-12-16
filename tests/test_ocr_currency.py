"""An amount or text guess by itself is never enough to change a currency mark."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import pytest

from app.extractors.ocr_lite.currency import recover_currency


def drawn_sign():
    # Synthetic bowl and crossed ascender, independent of installed fonts.
    im = Image.new("L", (130, 65), 255)
    draw = ImageDraw.Draw(im)
    draw.ellipse((61, 20, 82, 48), outline=0, width=4)
    draw.rectangle((79, 8, 83, 48), fill=0)
    draw.rectangle((72, 14, 86, 16), fill=0)
    draw.rectangle((60, 52, 86, 54), fill=0)
    return im


def test_evidence_required():
    words = [("-15.600", [0, 8, 44, 49]), ("4", [60, 8, 87, 55])]
    im = drawn_sign()
    assert recover_currency(im, words) == ["-15.600", "₫"]
    assert recover_currency(im, words[1:]) == ["4"]
    assert recover_currency(im, [("mục", words[0][1]), words[1]]) == ["mục", "4"]
    assert recover_currency(im, [words[0], ("44", words[1][1])]) == ["-15.600", "44"]
    draw = ImageDraw.Draw(im)
    draw.rectangle((0, 52, 126, 54), fill=0)
    assert recover_currency(im, words) == ["-15.600", "4"]  # table rule
    draw.rectangle((0, 52, 126, 54), fill=255)
    assert recover_currency(im, words) == ["-15.600", "4"]  # no lower bar
    assert recover_currency(im, [words[0], ("đ", [0, 0, 100000, 100000])]) == ["-15.600", "đ"]


@pytest.mark.parametrize("family", ["liberation/LiberationSerif", "liberation/LiberationSans", "lato/Lato"])
@pytest.mark.parametrize("size", [34, 44, 54])
def test_printed_sign_and_controls(family, size):
    path = Path("/usr/share/fonts/truetype") / (family + "-Regular.ttf")
    if not path.exists():
        pytest.skip(f"optional font {family} unavailable")
    font = ImageFont.truetype(path, size)
    for glyph in ("₫", "đ", "4"):
        im = Image.new("L", (150, 120), 255)
        draw = ImageDraw.Draw(im)
        draw.text((50, 10), glyph + ".", font=font, fill=0)
        box = list(im.point(lambda a: a < 120).getbbox())
        amount = ("19,75", [0, 20, box[0] - 10, 65])
        for guess in ("đ.", "4."):
            expected = "₫." if glyph == "₫" else guess
            assert recover_currency(im, [amount, (guess, box)]) == ["19,75", expected]
