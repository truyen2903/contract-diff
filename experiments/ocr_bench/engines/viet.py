"""VietOCR vgg_transformer, dùng Tesseract PSM 3 để lấy vùng dòng."""

from .common import MODELS, line, run_cli
from .tesseract import tesseract_lines

CONFIG = MODELS / "viet/vgg_transformer.yaml"


def prepare():
    from pathlib import Path
    from vietocr.tool.config import Cfg
    from vietocr.tool.utils import download_weights

    config = Cfg.load_config_from_name("vgg_transformer")
    path = Path(download_weights(config["weights"]))
    target = CONFIG.parent / path.name
    if path.resolve() != target.resolve():
        path.replace(target)
    config["weights"] = target.name
    config.save(CONFIG)


def recognize(args):
    import torch
    from PIL import Image
    from vietocr.tool.config import Cfg
    from vietocr.tool.predictor import Predictor

    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    config = Cfg.load_config_from_file(CONFIG)
    config["weights"] = str(CONFIG.parent / config["weights"].rsplit("/", 1)[-1])
    config["device"] = "cpu"
    config["cnn"]["pretrained"] = False
    config["predictor"]["beamsearch"] = False
    detector = list(tesseract_lines(args.image, args.dpi))
    recognizer = Predictor(config)
    recognizer.model.eval()
    with Image.open(args.image) as source, torch.inference_mode():
        image = source.convert("RGB")
        crops = []
        for entry in detector:
            x0, y0, x1, y1 = entry["bbox"]
            padding = max(2, round((y1 - y0) * .15))
            crops.append(image.crop((max(0, x0 - padding), max(0, y0 - padding),
                                     min(image.width, x1 + padding), min(image.height, y1 + padding))))
        texts, scores = recognizer.predict_batch(crops, return_prob=True)
    for entry, text, confidence in zip(detector, texts, scores, strict=True):
        yield line(text, entry["bbox"], confidence)


if __name__ == "__main__":
    run_cli("viet-transformer", recognize)
