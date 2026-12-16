"""RapidOCR ONNX, PP-OCRv5 mobile và từ điển Latin."""

from .common import MODELS, polygon_line, run_cli

DETECTOR = MODELS / "rapid/ch_PP-OCRv5_det_mobile.onnx"
RECOGNIZER = MODELS / "rapid/latin_PP-OCRv5_rec_mobile.onnx"


def recognize(args):
    import cv2
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

    cv2.setNumThreads(4)
    for path in (DETECTOR, RECOGNIZER):
        if not path.is_file():
            raise FileNotFoundError(path)
    ocr = RapidOCR(params={
        "Global.model_root_dir": str(DETECTOR.parent), "Global.use_cls": False,
        "Global.log_level": "error",
        "EngineConfig.onnxruntime.intra_op_num_threads": 4,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        "Det.ocr_version": OCRVersion.PPOCRV5, "Det.model_type": ModelType.MOBILE,
        "Det.model_path": str(DETECTOR),
        "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE,
        "Rec.lang_type": LangRec.LATIN, "Rec.model_path": str(RECOGNIZER),
    })
    result = ocr(str(args.image))
    if result.boxes is not None:
        for box, text, confidence in zip(result.boxes, result.txts, result.scores, strict=True):
            yield polygon_line(text, box, confidence)


if __name__ == "__main__":
    run_cli("rapid-latin", recognize)
