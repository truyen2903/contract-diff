"""Optional, offline RapidOCR for scans with a visible ruled table."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import tempfile

MODEL_NAMES = ("ch_PP-OCRv5_det_mobile.onnx", "latin_PP-OCRv5_rec_mobile.onnx")
ENGINE_LABEL = "rapidocr-latin-ruled-table"


def local_paths() -> tuple[Path, Path] | None:
    python = os.environ.get("CONTRACTDIFF_OCR_RAPID_PYTHON")
    models = os.environ.get("CONTRACTDIFF_OCR_RAPID_MODEL_DIR")
    if python and models:
        executable, directory = Path(python), Path(models)
        if executable.is_absolute() and directory.is_absolute():
            return executable, directory
    return None


def cache_identity() -> str:
    paths = local_paths()
    if paths is None:
        return ""
    python, models = paths
    stamps = []
    for file in (python, *(models / name for name in MODEL_NAMES)):
        try:
            stat = file.stat()
            stamps.append((str(file), stat.st_size, stat.st_mtime_ns))
        except OSError:
            stamps.append((str(file), 0, 0))
    return "rapid-table-v2:" + json.dumps(stamps)


def has_ruled_table(image) -> bool:
    import numpy as np

    dark = np.asarray(image.convert("L")) <= 110

    def thin_runs(values, threshold, thickness):
        positions = np.flatnonzero(values >= threshold)
        return [
            run for run in np.split(positions, np.flatnonzero(np.diff(positions) > 1) + 1)
            if 0 < len(run) <= thickness
        ]

    horizontal = thin_runs(dark.mean(1), 0.42, max(4, image.height // 320))
    vertical = thin_runs(dark.mean(0), 0.30, max(4, image.width // 320))
    if len(horizontal) < 4 or len(vertical) < 4:
        return False
    width = vertical[-1][-1] - vertical[0][0] + 1
    height = horizontal[-1][-1] - horizontal[0][0] + 1
    return bool(width >= 0.45 * image.width and height >= 0.25 * image.height)


def sorted_rows(raw, width, height):
    """Group nearby line centers, then order cells across each row."""
    if not isinstance(raw, list) or len(raw) > 10000:
        return []
    lines = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            return []
        box = item.get("bbox")
        confidence = item.get("conf")
        text = item["text"].strip()
        if (not text or len(text) > 2000 or "\n" in text or not isinstance(box, list) or len(box) != 4
                or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in box)
                or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1):
            return []
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            return []
        lines.append(dict(text=text, bbox=box, confidence=confidence))
    if not lines:
        return []

    def center(line):
        return (line["bbox"][1] + line["bbox"][3]) / 2

    height = statistics.median(line["bbox"][3] - line["bbox"][1] for line in lines)
    bands = []
    for line in sorted(lines, key=center):
        if not bands or center(line) - center(bands[-1][0]) > height * 0.28:
            bands.append([])
        bands[-1].append(line)
    return [line for band in bands for line in sorted(band, key=lambda line: line["bbox"][0])]


def read_table(image, dpi, seconds):
    paths = local_paths()
    if paths is None or seconds < 3:
        return []
    python, models = paths
    if not python.is_file() or not all((models / name).is_file() for name in MODEL_NAMES):
        return []
    if not has_ruled_table(image):
        return []
    import logging
    from PIL import Image

    # Leave time for the established OCR path if the optional process fails.
    try:
        with tempfile.TemporaryDirectory(prefix="cdrapid-") as folder:
            root = Path(folder)
            raster, result = root / "input.png", root / "result.json"
            factor = min(200 / dpi, 1)
            size = max(1, round(image.width * factor)), max(1, round(image.height * factor))
            image.resize(size, Image.Resampling.LANCZOS).save(raster)
            subprocess.run(
                [str(python), "-m", "app.extractors.ocr_lite.table_ocr", str(models), str(raster), str(result)],
                timeout=min(10, seconds / 3), check=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env=dict(os.environ, OMP_THREAD_LIMIT="1", OPENBLAS_NUM_THREADS="1"),
            )
            if result.stat().st_size > 8 * 1024 * 1024:
                return []
            lines = sorted_rows(json.loads(result.read_text(encoding="utf-8")), *size)
    except (ValueError, OSError, TypeError, KeyError, subprocess.SubprocessError) as error:
        logging.getLogger(__name__).info("Offline table OCR unavailable (%s)", type(error).__name__)
        return []

    for line in lines:
        x0, y0, x1, y1 = line["bbox"]
        fx, fy = image.width / size[0], image.height / size[1]
        line["bbox"] = [x0 * fx, y0 * fy, x1 * fx, y1 * fy]
        line["word_confidences"] = [line["confidence"]] * len(line["text"].split())
        line["engine"] = ENGINE_LABEL
    return lines


def worker(models, raster, result):
    import cv2
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
    from rapidocr.utils.download_file import DownloadFile

    cv2.setNumThreads(4)

    def missing_local_asset(*args, **kwargs):
        raise FileNotFoundError("OCR model asset is unavailable offline")

    # Importing RapidOCR uses local Python packages. Its lazy initialization
    # must also stay offline if a model is missing its character dictionary.
    DownloadFile.run = missing_local_asset
    detector, recognizer = (models / name for name in MODEL_NAMES)
    if not detector.is_file() or not recognizer.is_file():
        raise FileNotFoundError("Both local PP-OCRv5 models are required")
    runner = RapidOCR(params={
        "Global.model_root_dir": str(models),
        "Global.use_cls": False,
        "Global.log_level": "error",
        "EngineConfig.onnxruntime.intra_op_num_threads": 4,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        "Det.ocr_version": OCRVersion.PPOCRV5,
        "Det.model_type": ModelType.MOBILE,
        "Det.model_path": str(detector),
        "Rec.ocr_version": OCRVersion.PPOCRV5,
        "Rec.model_type": ModelType.MOBILE,
        "Rec.lang_type": LangRec.LATIN,
        "Rec.model_path": str(recognizer),
    })
    output = runner(str(raster))
    lines = []
    if output.boxes is not None:
        for box, text, confidence in zip(output.boxes, output.txts, output.scores, strict=True):
            xs, ys = zip(*box)
            lines.append(dict(text=text, bbox=[float(min(xs)), float(min(ys)),
                                                float(max(xs)), float(max(ys))],
                              conf=float(confidence)))
    result.write_text(json.dumps(lines, ensure_ascii=False, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    import sys

    worker(*map(Path, sys.argv[1:]))
