"""Adapter gọi đúng engine OCR đã tích hợp trong ứng dụng (app/extractors/ocr_lite/engines.py).

Chạy bằng Python của ứng dụng (.venvs/app trỏ tới .venv của repo). ``--config`` là tên trong ENGINES của app.
"""

from app.extractors.ocr_lite.engines import get_engine

from .common import line, run_cli


def recognize(args):
    engine = get_engine(args.config)
    for entry in engine.recognize(str(args.image), args.dpi, 120):
        yield line(entry["text"], entry["bbox"], entry["confidence"])


def configure(parser):
    parser.add_argument("--config", required=True)


if __name__ == "__main__":
    run_cli(lambda args: "app-" + args.config, recognize, configure)
