"""Integrity and review-gate tests; never execute ContractDiff."""
import copy
import tempfile
import unittest
from pathlib import Path

from pilot_lib import clean_page, make_changes, validate_review, write_json, sha256, load_verified


class PilotTests(unittest.TestCase):
    def dataset(self):
        return {"dataset_id": "pilot-v1", "pairs": [{"pair_id": "N01", "changes": [
            {"change_id": "N01-C001", "proposal": {"labels": ["MODIFIED"],
             "meaning_changed": True, "description": "Đổi thời hạn", "old_quote": "30 ngày",
             "new_quote": "45 ngày"}}]}]}

    def decisions(self):
        return {"dataset_id": "pilot-v1", "dataset_sha256": "abc", "reviewer": "Tác giả",
                "decisions": {"N01-C001": {"decision": "accept", "reviewed_at": "2026-11-29T01:00:00Z"}}}

    def test_gate_blocks_partial_review_and_anonymous_signoff(self):
        review = self.decisions()
        review["decisions"] = {}
        with self.assertRaisesRegex(ValueError, "chưa duyệt"):
            validate_review(self.dataset(), "abc", review)
        review = self.decisions()
        review["reviewer"] = " "
        with self.assertRaisesRegex(ValueError, "người duyệt"):
            validate_review(self.dataset(), "abc", review)

    def test_gate_binds_decisions_to_exact_dataset_and_ids(self):
        for change in ({"dataset_sha256": "stale"}, {"dataset_id": "other"},
                       {"decisions": {"unknown": {"decision": "accept"}}}):
            review = self.decisions() | change
            with self.assertRaises(ValueError):
                validate_review(self.dataset(), "abc", review)

    def test_correction_requires_note_and_complete_valid_events(self):
        review = self.decisions()
        item = review["decisions"]["N01-C001"]
        item.update(decision="fix", note="Kiểm tra lại loại thay đổi", events=[
            copy.deepcopy(self.dataset()["pairs"][0]["changes"][0]["proposal"])])
        result = validate_review(self.dataset(), "abc", review)
        self.assertEqual(result[0]["reviewed_changes"][0]["events"][0]["labels"], ["MODIFIED"])
        item["events"][0]["text_changed"] = None
        with self.assertRaises(ValueError):
            validate_review(self.dataset(), "abc", review)
        item["events"][0]["text_changed"] = True
        item["note"] = ""
        with self.assertRaises(ValueError):
            validate_review(self.dataset(), "abc", review)

    def test_exclusion_excludes_whole_pair_without_deleting_text(self):
        review = self.decisions()
        review["decisions"]["N01-C001"].update(decision="exclude", note="Cần kiểm tra bản nguồn")
        result = validate_review(self.dataset(), "abc", review)
        self.assertFalse(result[0]["include_in_evaluation"])
        self.assertEqual(len(self.dataset()["pairs"][0]["changes"]), 1)

    def test_exhaustive_diff_covers_each_changed_unit_once(self):
        old = [{"text": x, "pages": [1]} for x in ["Điều 1.", "30 ngày", "Bỏ dòng này", "Điều 2."]]
        new = [{"text": x, "pages": [2]} for x in ["Điều 1.", "45 ngày", "Điều 2.", "Thêm dòng"]]
        changes = make_changes("N01", old, new)
        self.assertEqual(len(changes), 2)
        self.assertEqual([c["opcode"] for c in changes], ["replace", "insert"])
        self.assertEqual(changes[0]["old_text"], "30 ngày\nBỏ dòng này")
        self.assertEqual(changes[1]["new_text"], "Thêm dòng")
        self.assertEqual(changes[0]["old_pages"], [1])

    def test_cleaning_preserves_content_and_records_removed_headers(self):
        units, removed = clean_page("12 CÔNG BÁO/Số 123/Ngày 01-01-2020\nĐiều 1. Giá trị\nGiá là 1.000.000 đồng.\nTheo Điều 2 của hợp đồng.", 4)
        self.assertEqual(len(removed), 1)
        self.assertIn("1.000.000 đồng.", "\n".join(x["text"] for x in units))
        self.assertIn("Theo Điều 2", "\n".join(x["text"] for x in units))

    def test_source_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "old.txt").write_text("old", encoding="utf-8")
            dataset = {"dataset_id": "pilot-v1", "pairs": [], "artifacts": {"old.txt": sha256(b"old")}}
            write_json(root / "dataset.json", dataset)
            write_json(root / "manifest.json", {"dataset_sha256": sha256((root / "dataset.json").read_bytes())})
            load_verified(root)
            (root / "old.txt").write_text("tampered", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "hash"):
                load_verified(root)

    def test_moved_quote_may_reference_another_region_but_not_another_document(self):
        dataset = self.dataset()
        dataset["pairs"][0].update(old_text="30 ngày\nNội dung được di chuyển", new_text="Nội dung được di chuyển\n45 ngày")
        review = self.decisions()
        review["decisions"]["N01-C001"].update(decision="fix", note="Di chuyển từ vùng khác", events=[{
            "labels": ["MOVED"], "meaning_changed": False, "description": "Đổi vị trí",
            "old_quote": "Nội dung được di chuyển", "new_quote": "Nội dung được di chuyển"}])
        validate_review(dataset, "abc", review)
        review["decisions"]["N01-C001"]["events"][0]["old_quote"] = "Trích dẫn không có thật"
        with self.assertRaises(ValueError):
            validate_review(dataset, "abc", review)

    def test_invalid_review_shapes_and_timestamps_are_rejected(self):
        for invalid in [None, [], "text"]:
            with self.assertRaises(ValueError):
                validate_review(self.dataset(), "abc", invalid)
        for invalid in [None, {"decision": "accept", "reviewed_at": "yesterday"},
                        {"decision": "accept", "reviewed_at": "2026-11-29T01:00:00"},
                        {"decision": "fix", "reviewed_at": "2026-11-29T01:00:00Z", "note": "QA", "events": [None]}]:
            review = self.decisions()
            review["decisions"]["N01-C001"] = invalid
            with self.assertRaises(ValueError):
                validate_review(self.dataset(), "abc", review)

    def test_finalizer_only_writes_after_full_review_and_never_scores(self):
        from finalize import finalize
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            dataset = self.dataset() | {"artifacts": {}}
            dataset["pairs"][0].update(kind="TEST_FIXTURE", root_cluster="test", old_file="old.txt", new_file="new.txt")
            write_json(root / "dataset.json", dataset)
            digest = sha256((root / "dataset.json").read_bytes())
            write_json(root / "manifest.json", {"dataset_sha256": digest})
            review = self.decisions() | {"dataset_sha256": digest}
            path = root / "decisions.json"
            write_json(path, review | {"decisions": {}})
            with self.assertRaises(ValueError):
                finalize(root, path)
            self.assertFalse((root / "reviewed").exists())
            write_json(path, review)
            result = finalize(root, path, check_only=True)
            self.assertFalse(result["contractdiff_executed"])
            self.assertFalse((root / "reviewed").exists())
            finalize(root, path)
            self.assertTrue((root / "reviewed/evaluation_inputs.json").is_file())
            import json
            inputs = json.loads((root / "reviewed/evaluation_inputs.json").read_text(encoding="utf-8"))
            self.assertEqual(inputs["scoring_target"], "text_change")
            self.assertFalse(inputs["semantic_fields_scored"])
            event = inputs["pairs"][0]["reviewed_events"][0]
            self.assertTrue(event["text_changed"])
            self.assertNotIn("meaning_changed", event)
            self.assertNotIn("semantic_review", event)
            reference = json.loads((root / "reviewed/semantic_reference.json").read_text(encoding="utf-8"))
            self.assertFalse(reference["scored"])
            self.assertTrue(reference["items"][0]["semantic_reviews"][0]["meaning_changed"])
            with self.assertRaises(ValueError):
                finalize(root, path)

    def test_ai_origin_is_preserved_and_never_called_human_verification(self):
        from pilot_lib import review_provenance
        review = self.decisions()
        review["decisions"]["N01-C001"].update(review_origin="ai", reviewed_by="Codex")
        result = validate_review(self.dataset(), "abc", review)
        self.assertEqual(result[0]["reviewed_changes"][0]["review_origin"], "ai")
        self.assertEqual(review_provenance(result)["label_status"], "AI_REVIEWED_DELEGATED_BY_AUTHOR")

    def test_format_only_is_a_text_change_with_optional_semantics(self):
        dataset = self.dataset()
        dataset["pairs"][0]["changes"][0]["proposal"].update(labels=["FORMAT_ONLY"], meaning_changed=None)
        result = validate_review(dataset, "abc", self.decisions())
        self.assertTrue(result[0]["reviewed_changes"][0]["events"][0]["text_changed"])
        self.assertIsNone(result[0]["reviewed_changes"][0]["events"][0]["semantic_review"]["meaning_changed"])


if __name__ == "__main__":
    unittest.main()
