"""Render the offline review page from the verified, unchanged dataset."""
import json
from pathlib import Path

from pilot_lib import load_verified, validate_review

ROOT = Path(__file__).resolve().parents[1]


def render(root=ROOT):
    data, digest = load_verified(root)
    embedded = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    ai = None
    if (root / "ai-review.json").exists():
        ai = json.loads((root / "ai-review.json").read_text(encoding="utf-8"))
        validate_review(data, digest, ai)
        if any(item.get("review_origin") != "ai" for item in ai["decisions"].values()):
            raise ValueError("Gói AI phải ghi rõ nguồn AI cho từng mục")
    ai_json = json.dumps(ai, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    template = (root / "tools/review_template.html").read_text(encoding="utf-8")
    text_js = (root / "tools/text_review.cjs").read_text(encoding="utf-8")
    (root / "review.html").write_text(template.replace("__DATA_JSON__", embedded).replace("__DATA_SHA__", digest).replace("__AI_REVIEW_JSON__", ai_json).replace("__TEXT_REVIEW_JS__", text_js),
                                      encoding="utf-8", newline="\n")


if __name__ == "__main__":
    render()
