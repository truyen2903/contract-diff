"""EasyOCR tiếng Việt với detector CRAFT và Latin generation 2."""

from .common import MODELS, polygon_line, run_cli


def create_ocr(download=False):
    import cv2
    import easyocr
    import torch

    cv2.setNumThreads(4)
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    models = MODELS / "easy"
    return easyocr.Reader(["vi"], gpu=False, model_storage_directory=str(models),
                          user_network_directory=str(models), download_enabled=download, verbose=False)


def recognize(args):
    for box, text, confidence in create_ocr().readtext(str(args.image), workers=0):
        yield polygon_line(text, box, confidence)


if __name__ == "__main__":
    run_cli("easy-vi", recognize)
