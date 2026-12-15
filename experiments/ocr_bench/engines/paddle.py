"""PaddleOCR CPU, PP-OCRv5 Vietnamese/Latin."""

import os

from .common import MODELS, polygon_line, run_cli

DETECTOR = "PP-OCRv5_mobile_det"
RECOGNIZER = "latin_PP-OCRv5_mobile_rec"
CACHE = MODELS / "paddle"


def create_ocr(download=False):
    os.environ["PADDLE_PDX_CACHE_HOME"] = str(CACHE)
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "bos")
    os.environ["HF_HOME"] = str(CACHE / "hf")
    options = {}
    if not download:
        for key, model in (("text_detection_model_dir", DETECTOR),
                           ("text_recognition_model_dir", RECOGNIZER)):
            path = CACHE / "official_models" / model
            if not path.is_dir():
                raise FileNotFoundError(path)
            options[key] = str(path)
    import cv2
    from paddleocr import PaddleOCR

    cv2.setNumThreads(4)
    return PaddleOCR(
        text_detection_model_name=DETECTOR, text_recognition_model_name=RECOGNIZER,
        device="cpu", cpu_threads=4, enable_mkldnn=False,
        use_doc_orientation_classify=False, use_doc_unwarping=False,
        use_textline_orientation=False, **options,
    )


def recognize(args):
    for page in create_ocr().predict(str(args.image)):
        for box, text, confidence in zip(page["rec_polys"], page["rec_texts"], page["rec_scores"], strict=True):
            yield polygon_line(text, box, confidence)


if __name__ == "__main__":
    run_cli("paddle-vi", recognize)
