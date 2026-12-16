"""Second reading of lines that carry critical tokens (amounts, dates, rates, negation, heading numbers).

A confident first reading can still be wrong (for example "45" read as "43" on a 200 DPI scan).
Each critical line is cropped from the rendered page, enlarged and read again as a single line with an
independent configuration (tessdata_best when available, otherwise the same model on an Otsu-binarized
crop). When the critical tokens of the two readings differ, the line is flagged for a person; the first
reading is kept as the text (the second reading is shown as a hint).
"""

from __future__ import annotations

import os
import time

from app.core import config
from app.extractors.ocr_lite.critical import critical_tokens
from app.extractors.ocr_lite.engines import TesseractEngine
from app.extractors.ocr_lite.limits import remaining
from app.extractors.ocr_lite.table_ocr import ENGINE_LABEL


def verifier() -> TesseractEngine | None:
    if os.environ.get("CONTRACTDIFF_OCR_VERIFY", "1") in ("0", "false", "off"):
        return None
    best = os.environ.get("CONTRACTDIFF_TESSDATA_BEST")
    if best and os.path.exists(os.path.join(best, "vie.traineddata")):
        return TesseractEngine("vie", 7, tessdata_dir=best, label="verify-best-psm7")
    return TesseractEngine("vie", 7, binarize=True, label="verify-otsu-psm7")


def verify_lines(image, lines_px: list[dict], engine: TesseractEngine, timeout: float, workdir: str) -> list[dict]:
    """Return one {"verified": bool | None, "second": str | None} per line (None when not checked)."""
    from concurrent.futures import ThreadPoolExecutor

    deadline = time.monotonic() + timeout
    width, height = image.size

    def check(index_line):
        index, line = index_line
        alternative_table = line.get("engine") == ENGINE_LABEL
        primary_tokens = critical_tokens(line["text"])
        if not alternative_table and not primary_tokens:
            return {"verified": None, "second": None}
        x0, y0, x1, y1 = line["bbox"]
        pad = max(4, int((y1 - y0) * 0.35))
        box = (max(0, int(x0) - pad), max(0, int(y0) - pad), min(width, int(x1) + pad), min(height, int(y1) + pad))
        if alternative_table and time.monotonic() >= deadline:
            return {"verified": False, "second": None}
        remaining(deadline)
        if (box[2] - box[0]) * (box[3] - box[1]) > 1_000_000 or box[2] <= box[0] or box[3] <= box[1]:
            return {"verified": False, "second": None}
        crop = image.crop(box)
        crop = crop.resize((crop.width * 2, crop.height * 2))
        path = os.path.join(workdir, f"line-{index}.png")
        crop.save(path)
        try:
            second_lines = engine.recognize(path, 600, remaining(deadline))
        except TimeoutError:
            if alternative_table:
                return {"verified": False, "second": None}
            raise
        except Exception:
            return {"verified": False, "second": None}
        finally:
            os.remove(path)
        second = " ".join(item["text"] for item in second_lines)
        return {"verified": (bool(second) or not alternative_table) and critical_tokens(second) == primary_tokens, "second": second}

    workers = config._bounded_int_env("CONTRACTDIFF_OCR_VERIFY_THREADS", 4, 1, 4)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(check, enumerate(lines_px)))
