"""Đo OCR từng trang, cô lập subprocess và dùng lại metrics tham chiếu."""

import argparse
from contextlib import suppress
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import signal
from statistics import mean, median
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from PIL import Image

from experiments.ocr import metrics
from .corpus import DATA, LABELS, ROOT, write_json
from .engines import paddle, rapid, viet

RESULTS = ROOT / "results"
TIMEOUT = 120
PREFIX = "experiments.ocr_bench.engines."
TESSDATA = Path(os.environ.get("TESSDATA_PREFIX", "/usr/share/tesseract-ocr/5/tessdata"))
DOC_TR = {"id": "doctr-vi", "status": "skipped", "version": "python-doctr 1.2.0",
          "license": "Apache-2.0", "models": [],
          "reason": "Wheel có vocab tiếng Việt nhưng các checkpoint OCR tích hợp dùng vocab tiếng Pháp. "
                    "Không có trọng số nhận dạng tiếng Việt tương thích trong wheel để chạy."}


@dataclass(frozen=True)
class Engine:
    module: str
    env: str
    license: str
    packages: tuple = ()
    models: tuple = ()
    options: tuple = ()

    def command(self):
        python = ROOT / ".venvs" / self.env / "bin/python"
        return [str(python), "-m", PREFIX + self.module, *self.options]


def tesseract_config(lang, psm, method=None):
    model_files = tuple(TESSDATA / f"{item}.traineddata" for item in lang.split("+"))
    options = ("--lang", lang, "--psm", str(psm))
    if method:
        options += ("--preprocess", method)
    return Engine("tesseract", "bench", "Apache-2.0", models=model_files, options=options)


ENGINES = {
    "tess-vie-psm3": tesseract_config("vie", 3),
    "tess-vie-psm6": tesseract_config("vie", 6),
    "tess-vie-eng-psm3": tesseract_config("vie+eng", 3),
    "tess-vie-psm3-otsu": tesseract_config("vie", 3, "otsu"),
    "tess-vie-psm3-sauvola": tesseract_config("vie", 3, "sauvola"),
    "rapid-latin": Engine("rapid", "rapid", "Apache-2.0", ("rapidocr", "onnxruntime"),
                          (rapid.DETECTOR, rapid.RECOGNIZER)),
    "paddle-vi": Engine("paddle", "paddle", "Apache-2.0", ("paddleocr", "paddlepaddle", "paddlex"),
                       tuple(paddle.CACHE / "official_models" / name / "inference.pdiparams"
                             for name in (paddle.DETECTOR, paddle.RECOGNIZER))),
    "viet-transformer": Engine("viet", "viet", "MIT (mã nguồn VietOCR)", ("vietocr", "torch"),
                              (viet.CONFIG.parent / "vgg_transformer.pth", TESSDATA / "vie.traineddata")),
    # Engine tích hợp trong ứng dụng (cần .venvs/app -> .venv của repo; tessdata_best trong CONTRACTDIFF_TESSDATA_BEST).
    **{f"app-{name}": Engine("app", "app", "Apache-2.0", options=("--config", name))
       for name in ("tesseract", "tesseract-otsu", "tesseract-sauvola", "tesseract-best", "tesseract-best-sauvola",
                    "tesseract-adaptive", "tesseract-best-adaptive")},
    "easy-vi": Engine("easy", "easy", "Apache-2.0 (mã nguồn EasyOCR)", ("easyocr", "torch"),
                      tuple(ROOT / ".models/easy" / name for name in ("craft_mlt_25k.pth", "latin_g2.pth"))),
}


def environment():
    return {**os.environ, "LC_ALL": "C", "PYTHONUTF8": "1", "OMP_NUM_THREADS": "4",
            "OPENBLAS_NUM_THREADS": "4", "MKL_NUM_THREADS": "4", "CUDA_VISIBLE_DEVICES": "",
            "HF_HUB_OFFLINE": "1"}


def get_metadata(name, engine):
    config = {"id": name, "status": "measured", "license": engine.license,
              "options": engine.options, "versions": {}, "models": []}
    paths = [path for path in engine.models if not path.is_file()]
    try:
        if not Path(engine.command()[0]).is_file():
            raise FileNotFoundError(f"Thiếu venv {engine.env}")
        if paths:
            raise FileNotFoundError("Thiếu model: " + ", ".join(path.name for path in paths))
        if engine.module == "viet" and not viet.CONFIG.is_file():
            raise FileNotFoundError(f"Thiếu cấu hình {viet.CONFIG.name}")
        if engine.module in {"tesseract", "viet"}:
            first = subprocess.check_output(["tesseract", "--version"], text=True).splitlines()[0]
            config["versions"]["tesseract"] = first.split()[1]
        if engine.packages:
            config["versions"].update(json.loads(subprocess.check_output([
                engine.command()[0], "-c",
                "import importlib.metadata as m, json, sys; print(json.dumps({x:m.version(x) for x in sys.argv[1:]}))",
                *engine.packages,
            ], text=True, stderr=subprocess.PIPE)))
        for path in engine.models:
            subdir = path.parent.name if path.suffix == ".pdiparams" else ""
            with path.open("rb") as file:
                checksum = hashlib.file_digest(file, "sha256").hexdigest()
            config["models"].append({"file": f"{subdir}/{path.name}".lstrip("/"),
                                     "bytes": path.stat().st_size, "sha256": checksum})
    except (OSError, subprocess.CalledProcessError) as error:
        config.update(status="skipped", reason=str(error))
    return config


def run_page(name, image, dpi):
    engine = ENGINES[name]
    with TemporaryDirectory() as folder:
        directory = Path(folder)
        out = directory / "ocr.json"
        perf = directory / "time.txt"
        command = ["/usr/bin/time", "-v", "-o", str(perf), *engine.command(),
                   "--image", str(image.resolve()), "--dpi", str(dpi), "--out", str(out)]
        start = time.perf_counter()
        with (directory / "stderr").open("w+b") as stderr:
            with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=stderr,
                                  env=environment(), start_new_session=True) as process:
                try:
                    process.wait(timeout=TIMEOUT)
                    status = "ok" if process.returncode == 0 else "error"
                except subprocess.TimeoutExpired:
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                    status = "timeout"
            elapsed = time.perf_counter() - start
            stderr.seek(max(0, stderr.tell() - 2048))
            log = stderr.read().decode("utf-8", errors="replace").strip()

        stats = perf.read_text() if perf.exists() else ""
        rss = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", stats)
        info = {"status": status, "wall_seconds": round(elapsed, 6),
                "peak_rss_kib": int(rss[1]) if rss else None}
        lines = []
        if status == "ok":
            try:
                payload = json.loads(out.read_text(encoding="utf-8"))
                seconds = payload["seconds"]
                if payload["engine"] != name or not math.isfinite(seconds) or seconds < 0:
                    raise ValueError("Sai định danh adapter hoặc thời gian")
                if not isinstance(payload["lines"], list):
                    raise ValueError("lines phải là mảng")
                for item in payload["lines"]:
                    if (not isinstance(item["text"], str) or not item["text"].strip()
                            or not metrics.valid_box(item["bbox"])
                            or not 0 <= item["conf"] <= 1):
                        raise ValueError("Dòng OCR sai schema")
                lines = payload["lines"]
                info["adapter_seconds"] = round(seconds, 6)
            except (OSError, ValueError, KeyError, TypeError) as error:
                info.update(status="error", error=str(error))
        elif status == "error":
            path_prefix = str(ROOT)
            info["error"] = log.replace(path_prefix + "/", "") or f"Mã thoát {process.returncode}"
        return lines, info


def scored_page(page, lines, image_size):
    # Adapter có hộp dòng. Ước lượng hộp từ theo vị trí ký tự chỉ để xử lý
    # điểm hòa khi căn các cụm quan trọng, không công bố IoU mức từ.
    width, height = image_size
    evidence, boxes = [], []
    for item in lines:
        x0, y0, x1, y1 = item["bbox"]
        x0, x1 = (v * page["width"] / width for v in (x0, x1))
        y0, y1 = (v * page["height"] / height for v in (y0, y1))
        boxes.append([x0, y0, x1, y1])
        text = metrics.normalize(item["text"])
        for word in re.finditer(r"\S+", text):
            a, b = (x0 + (x1 - x0) * i / len(text) for i in word.span())
            evidence.append({"text": word[0], "bbox": [a, y0, b, y1]})
    transcript = "\n".join(item["text"] for item in lines)
    scored = metrics.score_page(page, transcript, evidence, [])
    missing = 0
    for entry in page["lines"]:
        x0, y0, x1, y1 = entry["bbox"]
        intersections = sorted(
            (max(a, x0), min(c, x1)) for a, b, c, d in boxes
            if min(d, y1) - max(b, y0) >= .30 * (y1 - y0) and max(a, x0) < min(c, x1)
        )
        covered, right = 0., x0
        for a, c in intersections:
            covered += max(0., c - max(a, right))
            right = max(right, c)
        missing += covered < .25 * (x1 - x0)
    scored["missing_lines"] = [missing, len(page["lines"])]
    return scored, transcript


def timing(pages):
    times = [page["wall_seconds"] for page in pages]
    rss = [page["peak_rss_kib"] for page in pages if page["peak_rss_kib"] is not None]
    return {"pages": len(pages), "mean_s": mean(times) if times else None,
            "median_s": median(times) if times else None, "max_s": max(times, default=None),
            "peak_rss_kib": max(rss, default=None)}


def run_engine(group, name, source, destination):
    engine = ENGINES[name]
    metadata = get_metadata(name, engine)
    result = {"group": group, "engine": metadata}
    target = destination / group / f"{name}.json"
    if metadata["status"] == "skipped":
        write_json(target, result)
        print(f"{name}: {metadata['reason']}", flush=True)
        return

    truth_path = source / group / "truth.json"
    truth_bytes = truth_path.read_bytes()
    result["truth_sha256"] = hashlib.sha256(truth_bytes).hexdigest()
    pages, scores = [], []
    print(f"{group} / {name}", flush=True)
    for page in json.loads(truth_bytes)["pages"]:
        image = truth_path.parent / page["image"]
        dpi = page["condition"]["dpi"]
        with Image.open(image) as raster:
            size = raster.size
        lines, info = run_page(name, image, dpi)
        scored, transcript = scored_page(page, lines, size)
        pages.append({"id": page["id"], "dpi": dpi, **info, "text": transcript,
                      "cer_counts": scored["characters"], "missing_lines": scored["missing_lines"],
                      "critical": {key: scored["critical"][key] for key in LABELS},
                      "critical_errors": [e for e in scored["critical_errors"] if e["kind"] in LABELS]})
        scores.append(scored)
        print("." if info["status"] == "ok" else "!", end="", flush=True)
    print(flush=True)
    overall = metrics.aggregate(scores)
    missed = sum(s["missing_lines"][0] for s in scores)
    ref_lines = sum(s["missing_lines"][1] for s in scores)
    result.update(pages=pages, summary={
        "cer": overall["cer"], "wer": overall["wer"],
        "critical": {key: overall["critical"][key] for key in LABELS},
        "missing_lines": {"numerator": missed, "denominator": ref_lines, "value": missed / ref_lines},
        "errors": sum(p["status"] == "error" for p in pages),
        "timeouts": sum(p["status"] == "timeout" for p in pages),
        "timing": timing(pages),
        "timing_300_dpi": timing([page for page in pages if page["dpi"] == 300]),
    })
    write_json(target, result)


def ranked(directory):
    results = [json.loads(path.read_text(encoding="utf-8")) for path in directory.glob("*.json")]
    measured = [result for result in results if "summary" in result]
    def rank(result):
        score = result["summary"]
        accuracy = mean(score["critical"][label]["value"] for label in LABELS)
        return (-accuracy, score["cer"]["value"], score["timing_300_dpi"]["mean_s"], result["engine"]["id"])
    return sorted(measured, key=rank)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=("dev", "holdout"), default="dev")
    parser.add_argument("--engine", choices=ENGINES, nargs="+")
    parser.add_argument("--top", type=int, choices=(2, 3), help="Chốt 2–3 engine từ dev và chạy holdout.")
    parser.add_argument("--final", choices=ENGINES, nargs="+",
                        help="Kiểm tra cuối trên holdout cho các cấu hình đã chọn từ dev.")
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--results", type=Path, default=RESULTS)
    args = parser.parse_args()
    if sys.platform != "linux" or not Path("/usr/bin/time").is_file() or not shutil.which("tesseract"):
        parser.error("Cần Linux, GNU /usr/bin/time và Tesseract")
    if args.top and (args.group != "holdout" or args.engine):
        parser.error("--top chỉ đi với --group holdout, không dùng cùng --engine")
    if args.group == "holdout" and args.final:
        # Kiểm tra cuối của cấu hình tích hợp: ghi rõ danh sách chọn tay để không lẫn với --top.
        names = args.final
        write_json(args.results / "holdout/selection-final.json", {"group": "dev", "engines": names,
                   "note": "Chọn tay từ kết quả dev cho kiểm tra cuối của engine tích hợp"})
    elif args.group == "holdout":
        if not args.top:
            parser.error("Dùng --top 2 hoặc --top 3 sau khi chạy xong dev")
        dev = ranked(args.results / "dev")
        completed = {p.stem for p in (args.results / "dev").glob("*.json")}
        if len(dev) < args.top or not set(ENGINES).issubset(completed):
            parser.error("Chưa đủ kết quả dev để chốt cấu hình")
        dev_truth = hashlib.sha256((args.data / "dev/truth.json").read_bytes()).hexdigest()
        if any(result["truth_sha256"] != dev_truth for result in dev):
            parser.error("Kết quả dev thuộc corpus khác. Chạy lại dev trước khi chốt holdout.")
        names = [result["engine"]["id"] for result in dev[:args.top]]
        write_json(args.results / "holdout/selection.json", {"group": "dev", "engines": names})
    else:
        names = args.engine or ENGINES
        write_json(args.results / "dev/doctr-vi.json", {"group": "dev", "engine": DOC_TR})
    os_release = platform.freedesktop_os_release()
    cpuinfo = Path("/proc/cpuinfo").read_text()
    cpu = re.search(r"model name\s*:\s*(.+)", cpuinfo)
    write_json(args.results / "machine.json", {"os": os_release["PRETTY_NAME"],
               "kernel": platform.release(), "cpu": cpu[1] if cpu else platform.machine(),
               "logical_cpus": len(os.sched_getaffinity(0)), "python": platform.python_version(),
               "timeout_s": TIMEOUT, "execution": "serial, CPU only", "threads": "1 Tesseract, 4 learned"})
    for name in names:
        run_engine(args.group, name, args.data, args.results)


if __name__ == "__main__":
    main()
