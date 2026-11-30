import unittest
from pilot_lib import normalize_text_event, validate_review


class TextSchemaTests(unittest.TestCase):
    def test_alias_change_is_text_change_with_separate_meaning(self):
        item = normalize_text_event({"labels": ["MODIFIED"], "meaning_changed": False,
            "description": "Đổi cách gọi", "old_quote": "Nhà thầu", "new_quote": "Bên nhận thầu"})
        self.assertTrue(item["text_changed"])
        self.assertFalse(item["semantic_review"]["meaning_changed"])
        self.assertNotIn("meaning_changed", item)

    def test_primary_review_accepts_unknown_or_absent_semantic_review(self):
        for semantic in ({}, {"meaning_changed": None}):
            event = {"labels": ["MODIFIED"], "text_changed": True, "semantic_review": semantic,
                     "description": "Đổi tên", "old_quote": "Nhà thầu", "new_quote": "Bên nhận thầu"}
            dataset = {"dataset_id": "test", "pairs": [{"pair_id": "N01", "changes": [{"change_id": "N01-C019", "proposal": event}]}]}
            review = {"dataset_id": "test", "dataset_sha256": "hash", "reviewer": "Tác giả",
                "annotation_schema": "text-change-v1", "decisions": {"N01-C019": {
                "decision": "fix", "note": "Đã đối chiếu chữ", "events": [event], "reviewed_at": "2026-11-29T01:00:00Z"}}}
            result = validate_review(dataset, "hash", review)
            self.assertTrue(result[0]["reviewed_changes"][0]["events"][0]["text_changed"])
            event["text_changed"] = None
            with self.assertRaisesRegex(ValueError, "văn bản"):
                validate_review(dataset, "hash", review)


if __name__ == "__main__":
    unittest.main()
