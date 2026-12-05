"""Run an OCR CLI against synthetic fixtures and optional external transcripts."""

import argparse
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.ocr.metrics import KINDS, aggregate, normalize, score_page, valid_box


ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SOURCES = {"OCR", "PDF_TEXT"}
GOLD_SOURCES = SOURCES | {"unknown"}


@dataclass
class Document:
    pdf: Path
    pages: list
    label: str
    corpus: str


def load_json(path):
    def invalid_constant(value):
        raise ValueError(f"JSON number {value!r} is not finite")
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=invalid_constant)


def check_gold(pages):
    if not isinstance(pages, list) or not pages:
        raise ValueError("reference needs a nonempty pages array")
    for index, page in enumerate(pages, 1):
        if type(page["page"]) is not int or page["page"] != index:
            raise ValueError(f"expected consecutive reference page {index}")
        if not isinstance(page["text"], str):
            raise ValueError(f"reference page {index} needs a text string")
        if page.get("source", "unknown") not in GOLD_SOURCES:
            raise ValueError(f"invalid source on reference page {index}")
        expected = normalize(page["text"]).split()
        if "words" in page:
            words = page["words"]
            if [word["text"] for word in words] != expected:
                raise ValueError(f"reference page {index} word list must reproduce reference text")
            if any("bbox" in word and not valid_box(word["bbox"]) for word in words):
                raise ValueError(f"invalid word box on reference page {index}")
        previous = 0
        for span in page.get("critical", []):
            start, end = span["start"], span["end"]
            if (type(start) is not int or type(end) is not int
                    or not previous <= start < end <= len(expected) or span["kind"] not in KINDS):
                raise ValueError(f"invalid critical span on reference page {index}")
            previous = end
        locations = set()
        for cell in page.get("cells", []):
            start, end = cell["start"], cell["end"]
            location = cell["table"], cell["row"], cell["column"]
            if (type(start) is not int or type(end) is not int
                    or not 0 <= start <= end <= len(expected) or not valid_box(cell["bbox"])
                    or normalize(cell["text"]) != " ".join(expected[start:end])
                    or location in locations):
                raise ValueError(f"invalid table cell on reference page {index}")
            locations.add(location)


def documents(directory, corpus):
    pdfs = sorted(p for p in directory.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")
    if not pdfs:
        raise ValueError(f"no PDFs found in the {corpus} corpus")
    for i, pdf in enumerate(pdfs, 1):
        label = str(pdf.relative_to(directory)) if corpus == "synthetic" else f"real-{i:03d}"
        truth = pdf.with_suffix(".truth.json")
        transcript = pdf.with_suffix(".txt")
        try:
            if truth.is_file():
                pages = load_json(truth)["pages"]
            elif corpus == "real" and transcript.is_file():
                sections = transcript.read_text(encoding="utf-8-sig").split("\f")
                pages = [{"page": j, "text": section.strip()}
                         for j, section in enumerate(sections, 1)]
            else:
                raise ValueError("missing .truth.json or permitted .txt sidecar")
            check_gold(pages)
            if corpus == "real":
                info = subprocess.check_output(["pdfinfo", str(pdf.resolve())], text=True,
                                               env={**os.environ, "LC_ALL": "C"},
                                               stderr=subprocess.DEVNULL)
                count = int(re.search(r"^Pages:\s+(\d+)", info, flags=re.M)[1])
                if len(pages) != count:
                    raise ValueError(f"expected {count} transcript pages, found {len(pages)}")
        except (KeyError, AttributeError, IndexError, TypeError, OSError, ValueError,
                subprocess.CalledProcessError) as error:
            detail = str(error) if corpus == "synthetic" or type(error) is ValueError else "invalid sidecar or PDF"
            raise ValueError(f"{label}: {detail}") from None
        yield Document(pdf.resolve(), pages, label, corpus)


def number(value, lower=0, upper=math.inf):
    return type(value) in (int, float) and math.isfinite(value) and lower <= value <= upper


def score_output(output, references):
    """Record schema issues and use whatever evidence was actually exported."""
    issues = []
    if not isinstance(output, dict):
        output = {}
        issues.append("output must be an object")
    reported = {}
    for key in ("timing_s", "peak_rss_mb"):
        value = output.get(key)
        reported[key] = value if number(value) else None
        if reported[key] is None:
            issues.append(f"invalid or missing {key}")
    observed = {}
    raw_pages = output.get("pages")
    if not isinstance(raw_pages, list):
        raw_pages = []
        issues.append("invalid or missing pages array")
    expected_ids = {page["page"] for page in references}
    for page in raw_pages:
        if not isinstance(page, dict) or type(page.get("page")) is not int:
            issues.append("page missing an integer page number")
            continue
        index = page["page"]
        if index in observed or index not in expected_ids:
            issues.append(f"duplicate or unexpected page {index}")
            continue
        observed[index] = page
    if list(observed) != sorted(observed):
        issues.append("pages are out of order")

    results = []
    for reference in references:
        index = reference["page"]
        if index not in observed:
            issues.append(f"missing page {index}")
            text, evidence, warnings = "", [], []
        else:
            text, evidence, warnings, problems = validate_page(observed[index], reference)
            issues.extend(f"page {index}: {problem}" for problem in problems)
        results.append({
            "page": index, "name": reference.get("name"),
            "source": reference.get("source", "unknown"), "language": reference.get("language", "unknown"),
            "condition": reference.get("condition", {}), "warnings": warnings,
            **score_page(reference, text, evidence, warnings),
        })
    return results, issues, reported


def validate_page(page, reference):
    issues = []
    text = page.get("text")
    if not isinstance(text, str):
        issues.append("invalid page text")
        text = ""
    warnings = page.get("warnings")
    if not isinstance(warnings, list) or any(not isinstance(w, str) for w in warnings):
        issues.append("warnings must be an array of strings")
        warnings = []
    width, height, rotation = (page.get(key) for key in ("width", "height", "rotation"))
    dims_valid = number(width, 0.01) and number(height, 0.01)
    if not dims_valid or type(rotation) is not int or rotation not in (0, 90, 180, 270):
        issues.append("invalid page geometry")
    else:
        expected = reference.get("width", width), reference.get("height", height)
        if abs(width - expected[0]) > 1 or abs(height - expected[1]) > 1:
            issues.append("page dimensions differ from unrotated reference by over one point")
        if "rotation" in reference and rotation != reference["rotation"]:
            issues.append("rotation differs from reference")
    source = page.get("source")
    if source not in tuple(SOURCES):
        issues.append("invalid page source")
    if reference.get("source") in SOURCES and source != reference["source"]:
        issues.append("page source differs from reference")

    def check_box(box, location):
        if not valid_box(box):
            issues.append(f"{location} has invalid bbox")
        elif dims_valid and (box[0] < -1 or box[1] < -1
                             or box[2] > width + 1 or box[3] > height + 1):
            issues.append(f"{location} has out-of-page bbox")

    lines = page.get("lines")
    if not isinstance(lines, list):
        issues.append("invalid lines array")
        lines = []
    evidence = []
    for line_number, line in enumerate(lines, 1):
        if not isinstance(line, dict) or not isinstance(line.get("words"), list):
            issues.append(f"line {line_number} has no words array")
            continue
        check_box(line.get("bbox"), f"line {line_number}")
        emitted = []
        for word_number, word in enumerate(line["words"], 1):
            location = f"line {line_number} word {word_number}"
            if not isinstance(word, dict) or not isinstance(word.get("text"), str):
                issues.append(f"{location} has invalid text or is missing")
                continue
            fragments = normalize(word["text"]).split()
            if not fragments:
                issues.append(f"{location} has empty text")
                continue
            check_box(word.get("bbox"), location)
            verified = word.get("verified")
            if type(verified) is not bool or "critical" not in word or (
                word["critical"] is not None and word["critical"] not in KINDS
            ):
                issues.append(f"{location} has invalid verified or critical metadata")
            word_source, confidence = word.get("source"), word.get("conf")
            if (word_source not in tuple(SOURCES) or word_source != source
                    or "conf" not in word or (word_source == "PDF_TEXT" and confidence is not None)
                    or (word_source == "OCR" and confidence is not None and not number(confidence, 0, 100))):
                issues.append(f"{location} has invalid source or confidence")
            readings = word.get("readings")
            if not isinstance(readings, list):
                issues.append(f"{location} is missing a readings array")
                readings = []
            configs = set()
            agreeing = set()
            for reading in readings:
                if (not isinstance(reading, dict) or not isinstance(reading.get("text"), str)
                        or not isinstance(reading.get("config"), str) or not reading["config"].strip()
                        or "conf" not in reading
                        or (reading["conf"] is not None and not number(reading["conf"], 0, 100))):
                    issues.append(f"{location} has an invalid reading")
                    continue
                config = normalize(reading["config"])
                configs.add(config)
                if normalize(reading["text"]) == normalize(word["text"]):
                    agreeing.add(config)
            if word_source == "OCR" and not configs:
                issues.append(f"{location} has no traceable OCR reading")
            if verified is True and len(agreeing) < 2:
                issues.append(f"{location} claims verification without two agreeing configurations")
            emitted.extend(fragments)
            for fragment in fragments:
                evidence.append({**word, "raw_text": word["text"], "text": fragment,
                                 "location": (line_number, word_number)})
        if not isinstance(line.get("text"), str) or normalize(line["text"]) != " ".join(emitted):
            issues.append(f"line {line_number} text differs from its words")
    return text, evidence, warnings, issues


def run_cli(command, cwd, doc, work, timeout):
    out, rss = work / "out.json", work / "rss.txt"
    start = time.perf_counter()
    # Kill an entire subprocess group on timeout, including its OCR workers.
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(work)}
    argv = [*command, "--pdf", str(doc.pdf), "--out", str(out)]
    with subprocess.Popen(["/usr/bin/time", "-f", "%M", "-o", str(rss), *argv], cwd=cwd,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          start_new_session=True, env=env) as process:
        try:
            _, stderr = process.communicate(timeout=timeout)
            failure = None if process.returncode == 0 else f"CLI exit {process.returncode}"
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            _, stderr = process.communicate()
            failure = f"CLI timed out after {timeout:g} s"
    elapsed = time.perf_counter() - start
    try:
        peak = int(rss.read_text(encoding="ascii").splitlines()[-1]) / 1024
    except (OSError, ValueError, IndexError):
        peak = None
    try:
        output = load_json(out) if failure is None else None
    except (OSError, ValueError):
        failure = "CLI produced no valid JSON output"
        output = None
    process_metrics = {"wall_s": elapsed, "peak_rss_mib": peak}
    if failure and stderr and doc.corpus == "synthetic":
        failure += f": {stderr[-1500:].decode('utf-8', errors='replace').strip()}"
    return output, process_metrics, failure


def redact_pages(pages):
    """Retain counts for external material, without any document content or metadata."""
    return [{key: page[key] for key in (
        "page", "characters", "words", "critical", "coordinate_iou",
        "coordinate_iou_at_0_5", "tables")}
        | {"critical_errors": [{key: error[key] for key in ("kind", "error", "verified", "silent")}
                               for error in page["critical_errors"]]} for page in pages]


def evaluate(command, cwd, docs, timeout):
    groups = {}
    with TemporaryDirectory(prefix=".run-", dir=HERE) as directory:
        for index, doc in enumerate(docs, 1):
            work = Path(directory) / str(index)
            work.mkdir()
            output, measured, failure = run_cli(command, cwd, doc, work, timeout)
            pages, issues, reported = score_output(output, doc.pages)
            groups.setdefault(doc.corpus, []).append({
                "document": doc.label,
                **({"sha256": hashlib.sha256(doc.pdf.read_bytes()).hexdigest()}
                   if doc.corpus == "synthetic" else {}),
                "execution_error": failure, "schema_issues": issues,
                "process": {**measured, "reported": reported},
                "pages": redact_pages(pages) if doc.corpus == "real" else pages,
            })
    result = {}
    for corpus, records in groups.items():
        pages = [page for record in records for page in record["pages"]]
        all_measured = [rec["process"]["peak_rss_mib"] for rec in records]
        summary = {
            **aggregate(pages),
            "documents": len(records), "pages": len(pages),
            "cli_failures": sum(record["execution_error"] is not None for record in records),
            "schema_issues": sum(len(record["schema_issues"]) for record in records),
            "total_wall_s": sum(rec["process"]["wall_s"] for rec in records),
            "max_measured_rss_mib": max((v for v in all_measured if v is not None), default=None),
        }
        result[corpus] = {"summary": summary, "documents": records}
        if corpus == "synthetic":
            for key in ("language", "source"):
                result[corpus][f"by_{key}"] = {
                    label: aggregate([page for page in pages if page[key] == label])
                    for label in sorted({page[key] for page in pages})
                }
    return result


def print_summary(corpus, summary):
    def percent(item):
        return f"{item['value']:.2%} ({item['numerator']:.4g}/{item['denominator']})" if (
            item["value"] is not None) else "n/a"

    print(f"{corpus}: {summary['documents']} documents, {summary['pages']} pages")
    print(f"  CER {percent(summary['cer'])} | WER {percent(summary['wer'])}")
    for kind, item in summary["critical"].items():
        print(f"  {kind:<8} {percent(item)} | {item['unexpected']} unexpected")
    print(f"  mean word IoU {percent(summary['coordinate_iou'])} | "
          f"IoU ≥ 0.5 {percent(summary['coordinate_iou_at_0_5'])}")
    print("  tables " + " | ".join(f"{name} {percent(item)}"
                                 for name, item in summary["tables"].items()))
    rss = summary["max_measured_rss_mib"]
    rss_label = f"{rss:.1f} MiB" if rss is not None else "n/a"
    print(f"  wall {summary['total_wall_s']:.3f} s | measured peak RSS {rss_label}")
    print(f"  SILENT ERRORS {summary['silent_errors']}/{summary['critical_error_count']} critical errors"
          f" | {summary['cli_failures']} CLI failures | {summary['schema_issues']} schema issues")
    print("  silent by category " + ", ".join(f"{k}={n}" for k, n in summary["silent_by_kind"].items()))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    implementation = parser.add_mutually_exclusive_group(required=True)
    implementation.add_argument("--impl-root", type=Path, help="checkout containing app.extractors.ocr")
    implementation.add_argument("--baseline", action="store_true", help="run fixed Tesseract adapter")
    parser.add_argument("--python", default=sys.executable, help="implementation Python executable")
    parser.add_argument("--fixtures", type=Path, help="generated synthetic corpus")
    parser.add_argument("--real-dir", type=Path, help="external PDFs with .txt or .truth.json sidecars")
    parser.add_argument("--report", type=Path, help="destination for detailed JSON report")
    parser.add_argument("--timeout", type=float, default=120, help="per-PDF timeout in seconds")
    parser.add_argument("--fail-on-silent", action="store_true", help="return nonzero if any critical error is silent")
    args = parser.parse_args(argv)
    if not number(args.timeout, 0.001):
        parser.error("--timeout needs a finite positive value")

    cwd = args.impl_root.resolve() if args.impl_root else ROOT
    if not cwd.is_dir():
        parser.error("--impl-root must be a directory")
    executable = Path(args.python).expanduser()
    python = str(executable.absolute()) if executable.parent != Path(".") or executable.is_file() else args.python
    module = "experiments.ocr.baseline" if args.baseline else "app.extractors.ocr"
    try:
        docs = []
        if args.fixtures or not args.real_dir:
            docs.extend(documents(args.fixtures or HERE / "fixtures", "synthetic"))
        if args.real_dir:
            docs.extend(documents(args.real_dir, "real"))
        corpora = evaluate([python, "-B", "-m", module], cwd, docs, args.timeout)
        if args.report:
            args.report.write_text(json.dumps({"module": module, "corpora": corpora},
                                             ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as error:
        parser.exit(2, f"evaluation error: {error}\n")
    for corpus, data in corpora.items():
        print_summary(corpus, data["summary"])
    summaries = [data["summary"] for data in corpora.values()]
    return int(any(summary["cli_failures"] or summary["schema_issues"]
                   or (args.fail_on_silent and summary["silent_errors"]) for summary in summaries))


if __name__ == "__main__":
    sys.exit(main())
