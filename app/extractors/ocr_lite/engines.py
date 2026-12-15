"""Offline OCR engine adapters.

Every engine takes one rendered page image (PNG path, pixel frame of the displayed page) and returns
lines: ``{"text", "bbox": [x0, y0, x1, y1] in pixels, "confidence": 0..1, "word_confidences": [...]}``.
Engines run on CPU only and never reach the network.
"""

from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
import unicodedata


class OcrEngineError(RuntimeError):
    pass


def otsu_binarize(image_path: str) -> None:
    """Global Otsu threshold in place (grayscale PNG). Pure Pillow, no numpy."""
    from PIL import Image

    with Image.open(image_path) as source:
        image = source.convert("L")
    histogram = image.histogram()
    total = sum(histogram)
    sum_all = sum(index * count for index, count in enumerate(histogram))
    weight_bg = sum_bg = 0
    best, threshold = -1.0, 128
    for index, count in enumerate(histogram):
        weight_bg += count
        if weight_bg == 0:
            continue
        weight_fg = total - weight_bg
        if weight_fg == 0:
            break
        sum_bg += index * count
        mean_bg = sum_bg / weight_bg
        mean_fg = (sum_all - sum_bg) / weight_fg
        between = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
        if between > best:
            best, threshold = between, index
    image.point(lambda value: 255 if value > threshold else 0).save(image_path)


class TesseractEngine:
    """Tesseract 5 through its CLI (TSV output). Apache-2.0; ``vie`` traineddata from tessdata.

    ``tessdata_dir`` selects another model set (for example tessdata_best) without touching the system one.
    """

    def __init__(self, lang: str = "vie", psm: int = 3, binary: str | None = None,
                 tessdata_dir: str | None = None, binarize: bool = False, label: str | None = None):
        self.lang = lang
        self.psm = psm
        self.binary = binary or os.environ.get("CONTRACTDIFF_TESSERACT", "") or shutil.which("tesseract") or "tesseract"
        self.tessdata_dir = tessdata_dir
        self.binarize = binarize
        self.label = label

    @property
    def name(self) -> str:
        return self.label or f"tesseract-{self.lang}-psm{self.psm}"

    def _base(self) -> list[str]:
        command = [self.binary]
        if self.tessdata_dir:
            command += ["--tessdata-dir", self.tessdata_dir]
        return command

    def available(self) -> bool:
        try:
            out = subprocess.run(self._base() + ["--list-langs"], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return False
        langs = {line.strip() for line in out.stdout.splitlines()[1:]}
        return all(part in langs for part in self.lang.split("+"))

    def recognize(self, image_path: str, dpi: int, timeout: float) -> list[dict]:
        env = dict(os.environ, OMP_THREAD_LIMIT="1")
        if self.binarize:
            otsu_binarize(image_path)
        try:
            proc = subprocess.run(
                self._base() + [image_path, "stdout", "-l", self.lang, "--psm", str(self.psm),
                 "--dpi", str(dpi), "-c", "preserve_interword_spaces=1", "-c", "tessedit_create_tsv=1"],
                capture_output=True, timeout=timeout, env=env,
            )
        except subprocess.TimeoutExpired as error:
            raise TimeoutError("tesseract timeout") from error
        except OSError as error:
            raise OcrEngineError(f"cannot run tesseract: {error}") from error
        if proc.returncode != 0:
            raise OcrEngineError(proc.stderr.decode("utf-8", "replace")[-300:])
        return tsv_lines(proc.stdout.decode("utf-8", "replace"))


def tsv_lines(tsv: str) -> list[dict]:
    lines: dict[tuple[int, int, int], dict] = {}
    order: list[tuple[int, int, int]] = []
    reader = csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    for row in reader:
        try:
            if int(row["level"]) != 5:
                continue
            text = unicodedata.normalize("NFC", row["text"] or "").strip()
            conf = float(row["conf"])
            left, top, width, height = (int(row[k]) for k in ("left", "top", "width", "height"))
        except (KeyError, TypeError, ValueError):
            continue
        if not text or conf < 0:
            continue
        key = (int(row["block_num"]), int(row["par_num"]), int(row["line_num"]))
        line = lines.get(key)
        if line is None:
            line = lines[key] = {"words": [], "bbox": [left, top, left + width, top + height]}
            order.append(key)
        line["words"].append((text, conf / 100.0))
        box = line["bbox"]
        box[0], box[1] = min(box[0], left), min(box[1], top)
        box[2], box[3] = max(box[2], left + width), max(box[3], top + height)
    result = []
    for key in order:
        line = lines[key]
        confidences = [conf for _, conf in line["words"]]
        result.append({
            "text": " ".join(word for word, _ in line["words"]),
            "bbox": [float(v) for v in line["bbox"]],
            "confidence": round(sum(confidences) / len(confidences), 4),
            "word_confidences": [round(c, 4) for c in confidences],
        })
    return result


def _best_dir() -> str | None:
    return os.environ.get("CONTRACTDIFF_TESSDATA_BEST") or None


ENGINES = {
    # System tessdata (Debian/Ubuntu ship tessdata_fast), page segmentation PSM 3.
    "tesseract": lambda: TesseractEngine("vie", 3),
    "tesseract-otsu": lambda: TesseractEngine("vie", 3, binarize=True, label="tesseract-vie-psm3-otsu"),
    "tesseract-psm6": lambda: TesseractEngine("vie", 6),
    # tessdata_best models in CONTRACTDIFF_TESSDATA_BEST.
    "tesseract-best": lambda: TesseractEngine("vie", 3, tessdata_dir=_best_dir(), label="tesseract-best-vie-psm3"),
    "tesseract-best-otsu": lambda: TesseractEngine("vie", 3, tessdata_dir=_best_dir(), binarize=True,
                                                   label="tesseract-best-vie-psm3-otsu"),
}


def get_engine(name: str | None = None):
    name = name or os.environ.get("CONTRACTDIFF_OCR_ENGINE", "tesseract")
    try:
        return ENGINES[name]()
    except KeyError:
        raise OcrEngineError(f"unknown OCR engine {name!r}") from None
