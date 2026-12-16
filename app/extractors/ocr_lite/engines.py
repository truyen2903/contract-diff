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
import time
import unicodedata

from app.extractors.ocr_lite.limits import remaining


class OcrEngineError(RuntimeError):
    pass


class OcrEngineMissingError(OcrEngineError):
    """The engine binary cannot be started (not installed, wrong CONTRACTDIFF_TESSERACT path)."""


def otsu_binarize(image_path: str, out_path: str) -> None:
    """Global Otsu threshold of a grayscale image into ``out_path``. Pure Pillow, no numpy."""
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
    image.point(lambda value: 255 if value > threshold else 0).save(out_path)


class TesseractEngine:
    """Tesseract 5 through its CLI (TSV output). Apache-2.0; ``vie`` traineddata from tessdata.

    ``tessdata_dir`` selects another model set (for example tessdata_best) without touching the system one.
    """

    def __init__(self, lang: str = "vie", psm: int = 3, binary: str | None = None,
                 tessdata_dir: str | None = None, binarize: bool = False, label: str | None = None,
                 config: tuple[str, ...] = (), fallback: bool = False):
        self.lang = lang
        self.psm = psm
        self.binary = binary or os.environ.get("CONTRACTDIFF_TESSERACT", "") or shutil.which("tesseract") or "tesseract"
        self.tessdata_dir = tessdata_dir
        self.binarize = binarize
        self.label = label
        self.config = config
        self.fallback = fallback

    @property
    def name(self) -> str:
        return self.label or f"tesseract-{self.lang}-psm{self.psm}"

    def _base(self) -> list[str]:
        command = [self.binary]
        if self.tessdata_dir:
            command += ["--tessdata-dir", self.tessdata_dir]
        return command

    def available(self, timeout: float = 20.0) -> bool:
        try:
            out = subprocess.run(
                self._base() + ["--list-langs"],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        langs = {line.strip() for line in out.stdout.splitlines()[1:]}
        return all(part in langs for part in self.lang.split("+"))

    def recognize(self, image_path: str, dpi: int, timeout: float) -> list[dict]:
        deadline = time.monotonic() + timeout
        if not self.fallback:
            return self._recognize(image_path, dpi, timeout)

        from PIL import Image
        from app.extractors.ocr_lite.preprocess import clean_page, normalize_scan
        from app.extractors.ocr_lite.consensus import has_disagreements, reconcile

        def read(image, mapping, label, resolution, cutoff=deadline):
            path = image_path + ".clean.png"
            try:
                image.save(path, compress_level=1)
                result = self._recognize(path, resolution, remaining(cutoff))
            finally:
                if os.path.exists(path):
                    os.remove(path)
            for line in result:
                line["bbox"] = [round(v, 2) for v in mapping(line["bbox"])]
                line["_word_boxes"] = [mapping(box) for box in line.get("_word_boxes", [])]
                line["preprocess"] = label
            return result

        def read_page(source):
            scans = normalize_scan(source, dpi)

            def read_scan():
                scaled, mapping, resolution = next(scans)
                return read(scaled, mapping, "grayscale-deskew", resolution)

            lines = read_scan()
            if 240 <= dpi <= 360 and deadline - time.monotonic() >= 26 and _sideways(lines):
                alternatives = []
                for angle, turn in ((90, Image.Transpose.ROTATE_90), (270, Image.Transpose.ROTATE_270)):
                    upright = source.transpose(turn)
                    scaled, mapping, resolution = next(normalize_scan(upright, dpi))
                    try:
                        reading = read(scaled, mapping, "rotate-deskew", resolution,
                                       min(deadline - 15, time.monotonic() + 6))
                    except (TimeoutError, OcrEngineError, OSError):
                        continue
                    if not weak(reading) and not _sideways(reading):
                        alternatives.append((score(reading), angle, upright, reading))
                if alternatives:
                    quality, angle, upright, reading = max(alternatives, key=lambda item: item[0])
                    if quality > 1.25 * score(lines):
                        return _map_quarter_turn(with_cells(upright, reading), source.size, angle)

            if weak(lines):
                scans.close()
                cleaned, mapping, _ = clean_page(source, dpi)
                second = read(cleaned, mapping, "sauvola-deskew", max(dpi, 300))
                if score(second) > score(lines):
                    lines = second
            else:
                if dpi > 200:
                    other = read_scan()
                    if has_disagreements(lines, other):
                        reconcile(lines, other, read_scan())
                scans.close()
            return with_cells(source, lines)

        def with_cells(source, lines):
            from app.extractors.ocr_lite.cells import read_table

            cell_engine = TesseractEngine(self.lang, 6, binary=self.binary, tessdata_dir=self.tessdata_dir)
            value_engine = TesseractEngine(self.lang, 7, binary=self.binary, tessdata_dir=self.tessdata_dir)
            return read_table(source.convert("L"), dpi, lines, cell_engine, value_engine, deadline)

        with Image.open(image_path) as source:
            return read_page(source)

    def _recognize(self, image_path: str, dpi: int, timeout: float) -> list[dict]:
        env = dict(os.environ, OMP_THREAD_LIMIT="1")
        if self.binarize:
            # Never modify the caller's image: binarize into a sibling file.
            binary_path = image_path + ".otsu.png"
            otsu_binarize(image_path, binary_path)
            try:
                return self._run_tesseract(binary_path, dpi, timeout, env)
            finally:
                os.remove(binary_path)
        return self._run_tesseract(image_path, dpi, timeout, env)

    def _run_tesseract(self, image_path: str, dpi: int, timeout: float, env: dict) -> list[dict]:
        try:
            proc = subprocess.run(
                self._base() + [image_path, "stdout", "-l", self.lang, "--psm", str(self.psm),
                 "--dpi", str(dpi), "-c", "preserve_interword_spaces=1", "-c", "tessedit_create_tsv=1",
                 *[arg for item in self.config for arg in ("-c", item)]],
                capture_output=True, timeout=timeout, env=env,
            )
        except subprocess.TimeoutExpired as error:
            raise TimeoutError("tesseract timeout") from error
        except OSError as error:
            raise OcrEngineMissingError(f"cannot run tesseract: {error}") from error
        if proc.returncode != 0:
            raise OcrEngineError(proc.stderr.decode("utf-8", "replace")[-300:])
        return tsv_lines(proc.stdout.decode("utf-8", "replace"), image_path)


def score(lines: list[dict]) -> float:
    return sum(len(line["text"]) * line["confidence"] for line in lines)


def weak(lines: list[dict]) -> bool:
    """A reading too poor to trust: almost no text, or text read with low confidence on average."""
    chars = sum(len(line["text"]) for line in lines)
    if chars < 40:
        return True
    return score(lines) / chars < 0.60


def _sideways(lines):
    substantial = [(line["bbox"], len(line["text"])) for line in lines if len(line["text"]) > 4]
    tall = [length for (x0, y0, x1, y1), length in substantial if y1-y0 > 2*(x1-x0)]
    return len(tall) >= 5 and sum(tall) > .70 * sum(length for _, length in substantial)


def _map_quarter_turn(lines, size, angle):
    width, height = size

    def to_source(box):
        x0, y0, x1, y1 = box
        if angle == 90:
            return [width-y1, x0, width-y0, x1]
        return [y0, height-x1, y1, height-x0]

    # Iterate in reading order and keep positions in the source PDF frame.
    for line in lines:
        line["bbox"] = to_source(line["bbox"])
        if line.get("cell_boxes"):
            line["cell_boxes"] = [to_source(box) for box in line["cell_boxes"]]
        if line.get("_word_boxes"):
            line["_word_boxes"] = [to_source(box) for box in line["_word_boxes"]]
        line["_ocr_turn"] = angle
    return lines


def tsv_lines(tsv: str, image_path: str | None = None) -> list[dict]:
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
            line = lines[key] = {"words": [], "boxes": [], "bbox": [left, top, left + width, top + height]}
            order.append(key)
        line["words"].append((text, conf / 100.0))
        line["boxes"].append([left, top, left + width, top + height])
        box = line["bbox"]
        box[0], box[1] = min(box[0], left), min(box[1], top)
        box[2], box[3] = max(box[2], left + width), max(box[3], top + height)
    if image_path and any(word.rstrip(".,;:!?") in {"4", "đ"} for line in lines.values() for word, _ in line["words"]):
        from PIL import Image
        from app.extractors.ocr_lite.currency import recover_currency

        with Image.open(image_path) as image:
            for line in lines.values():
                pairs = [(word, box) for (word, _), box in zip(line["words"], line["boxes"])]
                readings = recover_currency(image, pairs)
                if any(new != old for new, (old, _) in zip(readings, pairs)):
                    line["raw_text"] = " ".join(old for old, _ in pairs)
                # Even a visually supported repair needs human review.
                line["words"] = [(new, confidence if new == old else 0.0)
                                 for new, (old, confidence) in zip(readings, line["words"])]
    result = []
    for key in order:
        line = lines[key]
        confidences = [conf for _, conf in line["words"]]
        result.append({
            "text": " ".join(word for word, _ in line["words"]),
            **({"raw_text": line["raw_text"]} if "raw_text" in line else {}),
            "bbox": [float(v) for v in line["bbox"]],
            "_word_boxes": line["boxes"],
            "confidence": round(sum(confidences) / len(confidences), 4),
            "word_confidences": [round(c, 4) for c in confidences],
        })
    return result


def _best_dir() -> str | None:
    return os.environ.get("CONTRACTDIFF_TESSDATA_BEST") or None


ENGINES = {
    # System tessdata (Debian/Ubuntu ship tessdata_fast), page segmentation PSM 3.
    "tesseract": lambda: TesseractEngine("vie", 3),
    # Same, with the adaptive fallback (deskew + Sauvola) for pages whose plain reading is weak.
    "tesseract-adaptive": lambda: TesseractEngine("vie", 3, fallback=True, label="tesseract-vie-psm3-adaptive"),
    "tesseract-best-adaptive": lambda: TesseractEngine("vie", 3, tessdata_dir=_best_dir(), fallback=True,
                                                       label="tesseract-best-vie-psm3-adaptive"),
    "tesseract-otsu": lambda: TesseractEngine("vie", 3, binarize=True, label="tesseract-vie-psm3-otsu"),
    "tesseract-psm6": lambda: TesseractEngine("vie", 6),
    # Tesseract's built-in adaptive (Sauvola) thresholding instead of its default global Otsu.
    "tesseract-sauvola": lambda: TesseractEngine("vie", 3, config=("thresholding_method=2",),
                                                 label="tesseract-vie-psm3-sauvola"),
    # tessdata_best models in CONTRACTDIFF_TESSDATA_BEST.
    "tesseract-best-sauvola": lambda: TesseractEngine("vie", 3, tessdata_dir=_best_dir(),
                                                      config=("thresholding_method=2",),
                                                      label="tesseract-best-vie-psm3-sauvola"),
    "tesseract-best": lambda: TesseractEngine("vie", 3, tessdata_dir=_best_dir(), label="tesseract-best-vie-psm3"),
    "tesseract-best-otsu": lambda: TesseractEngine("vie", 3, tessdata_dir=_best_dir(), binarize=True,
                                                   label="tesseract-best-vie-psm3-otsu"),
}


def get_engine(name: str | None = None):
    name = name or os.environ.get("CONTRACTDIFF_OCR_ENGINE", "tesseract-adaptive")
    try:
        return ENGINES[name]()
    except KeyError:
        raise OcrEngineError(f"unknown OCR engine {name!r}") from None
