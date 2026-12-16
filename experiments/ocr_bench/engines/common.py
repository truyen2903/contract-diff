"""Giao diện dòng lệnh chung cho các adapter OCR."""

import argparse
import json
from pathlib import Path
import time

MODELS = Path(__file__).resolve().parents[1] / ".models"


def line(text, bbox, confidence):
    return {"text": str(text).strip(), "bbox": [round(float(v), 3) for v in bbox],
            "conf": round(max(0., min(1., float(confidence))), 5)}


def polygon_line(text, vertices, confidence):
    xs, ys = zip(*vertices)
    return line(text, (min(xs), min(ys), max(xs), max(ys)), confidence)


def run_cli(engine, recognize, configure=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--dpi", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    if configure:
        configure(parser)
    args = parser.parse_args()
    start = time.perf_counter()
    lines = [entry for entry in recognize(args) if entry["text"]]
    result = {"engine": engine(args) if callable(engine) else engine,
              "lines": lines, "seconds": time.perf_counter() - start}
    args.out.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
