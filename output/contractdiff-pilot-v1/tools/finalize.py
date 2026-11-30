"""Freeze reviewed event labels, without running or scoring ContractDiff."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from pilot_lib import TEXT_SCHEMA, load_verified, review_provenance, sha256, validate_review, write_json

ROOT = Path(__file__).resolve().parents[1]


def finalize(root, decision_path, check_only=False):
    dataset, digest = load_verified(root)
    raw = Path(decision_path).read_bytes()
    review = json.loads(raw)
    pairs = validate_review(dataset, digest, review)
    included = sum(p["include_in_evaluation"] for p in pairs)
    if not included:
        raise ValueError("Không còn cặp nào được giữ để đánh giá")
    result = {"dataset_id": dataset["dataset_id"], "dataset_sha256": digest,
              "decisions_sha256": sha256(raw), "reviewer": review["reviewer"].strip(),
              "finalized_at": datetime.now(timezone.utc).isoformat(),
              "annotation_schema": TEXT_SCHEMA, "scoring_target": "text_change", "semantic_fields_scored": False,
              **review_provenance(pairs),
              "independent_annotation": False, "scientific_eligible": False,
              "contractdiff_executed": False, "included_pairs": included,
              "excluded_pairs": len(pairs) - included, "pairs": pairs,
              "evaluation_scope": "Text-change pilot. Semantic opinions are separate, unscored references; no RQ1 node gold or complete RQ2 edge gold."}
    if not check_only:
        folder = Path(root) / "reviewed"
        if folder.exists():
            raise ValueError("Thư mục reviewed đã tồn tại; không ghi đè bản nhãn đã chốt")
        folder.mkdir()
        write_json(folder / "reviewed_labels.json", result)
        write_json(folder / "review_decisions.json", review)
        inputs = []
        for pair, reviewed in zip(dataset["pairs"], pairs):
            if not reviewed["include_in_evaluation"]:
                continue
            inputs.append({"pair_id": pair["pair_id"], "kind": pair["kind"],
                           "root_cluster": pair["root_cluster"], "old_file": pair["old_file"],
                           "new_file": pair["new_file"], "dataset_sha256": digest,
                           "reviewed_events": [dict({key: value for key, value in event.items() if key != "semantic_review"}, review_item_id=change["change_id"],
                                                    review_origin=change["review_origin"], reviewed_by=change["reviewed_by"],
                                                    review_scope=change["review_scope"], confidence=change["confidence"],
                                                    needs_atomic_decomposition=change["needs_atomic_decomposition"],
                                                    table_coordinate=change["table_coordinate"])
                                               for change in reviewed["reviewed_changes"] for event in change["events"]]})
        write_json(folder / "evaluation_inputs.json", {"dataset_id": dataset["dataset_id"],
                   "dataset_sha256": digest, "mode": "PILOT_ONLY", "contractdiff_executed": False,
                   "annotation_schema": TEXT_SCHEMA, "scoring_target": "text_change", "semantic_fields_scored": False,
                   "scientific_eligible": False, **review_provenance(pairs), "pairs": inputs})
        write_json(folder / "semantic_reference.json", {"dataset_id": dataset["dataset_id"],
                   "dataset_sha256": digest, "scored": False, "usage": "REFERENCE_ONLY_NOT_SYSTEM_EVALUATION",
                   "items": [{"pair_id": pair["pair_id"], "change_id": change["change_id"],
                              "semantic_reviews": [event["semantic_review"] for event in change["events"]]}
                             for pair in pairs for change in pair["reviewed_changes"]]})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decisions", required=True, type=Path)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    try:
        result = finalize(ROOT, args.decisions, args.check_only)
    except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        parser.exit(1, f"Chưa chốt được nhãn: {error}\n")
    print(f"Đã xác minh: {result['included_pairs']} cặp giữ lại, {result['excluded_pairs']} cặp loại.")
    print(f"Nguồn duyệt: người dùng {result['human_reviewed_items']}, AI {result['ai_reviewed_items']} mục.")
    print("Lệnh này chỉ kiểm tra/chốt nhãn, không chạy hệ thống. Chưa phải gold gán nhãn độc lập.")
    if not args.check_only:
        print(ROOT / "reviewed" / "reviewed_labels.json")
