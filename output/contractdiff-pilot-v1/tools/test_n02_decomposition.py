"""Evidence/coverage checks for curated N02 annotations; no ContractDiff execution."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import unittest

from n02_decomposition import TARGETS, apply_decomposition, decompose
from pilot_lib import load_verified, validate_review

ROOT = Path(__file__).resolve().parents[1]


class DecompositionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.digest = load_verified(ROOT)
        cls.pair = next(p for p in cls.data['pairs'] if p['pair_id'] == 'N02')
        cls.annotation = decompose(cls.data)

    def test_all_target_text_covered_once_and_context_not_double_scored(self):
        annotation = self.annotation
        all_items = [e for events in annotation['events'].values() for e in events] + annotation['unchanged_segments']
        for side in ('old', 'new'):
            text = self.pair[side + '_text']
            offsets = [0]
            for line in text.splitlines():
                offsets.append(offsets[-1] + len(line) + 1)
            expected = set()
            for c in self.pair['changes']:
                if c['change_id'] in TARGETS:
                    a, b = c[side + '_range']
                    expected.update(i for i in range(offsets[a], offsets[b] - 1) if not text[i].isspace())
            actual = Counter()
            for item in all_items:
                for span in item['coverage'][side]:
                    actual.update(i for i in range(span['start'], span['end']) if not text[i].isspace())
            missing, extra = expected - actual.keys(), actual.keys() - expected
            self.assertFalse(missing, f'{side}: missing characters: {[(i,text[max(0,i-30):i+60]) for i in sorted(missing)[:4]]}')
            self.assertFalse(extra, f'{side}: context scored as target')
            self.assertTrue(all(count == 1 for count in actual.values()), f'{side}: duplicated source characters')

    def test_exact_quotes_stable_ids_and_bounded_granularity(self):
        ids = []
        for cid, events in self.annotation['events'].items():
            self.assertGreater(len(events), 5)
            for e in events:
                ids.append(e['event_id'])
                self.assertTrue(e['event_id'].startswith(cid + '-E'))
                self.assertTrue(e['text_changed'])
                self.assertIsNone(e['semantic_review']['meaning_changed'])
                for side in ('old', 'new'):
                    location, quote = e[side + '_location'], e[side + '_quote']
                    self.assertLess(len(quote), 2200, e['event_id'])
                    if location:
                        self.assertEqual(self.pair[side + '_text'][location['start']:location['end']], quote)
                        self.assertTrue(location['pages'])
                        self.assertEqual(location['source_id'], self.pair[side + '_source'])
                    else:
                        self.assertEqual(quote, '')
        self.assertEqual(len(ids), len(set(ids)))

    def test_only_target_decisions_change_and_history_is_retained(self):
        original = json.loads((ROOT / 'ai-review.json').read_text(encoding='utf-8'))
        before = deepcopy(original)
        result, _ = apply_decomposition(original, self.data)
        self.assertEqual(original, before)
        for cid in original['decisions']:
            if cid not in TARGETS:
                self.assertEqual(result['decisions'][cid], original['decisions'][cid])
            self.assertFalse(result['decisions'][cid].get('needs_atomic_decomposition'))
        validate_review(self.data, self.digest, result)
        again, _ = apply_decomposition(result, self.data)
        self.assertEqual(result, again)

    def test_export_keeps_event_identity_and_separates_optional_semantics(self):
        import tempfile
        from unittest.mock import patch
        from finalize import finalize
        from pilot_lib import write_json
        review = json.loads((ROOT / 'ai-review.json').read_text(encoding='utf-8'))
        review, _ = apply_decomposition(review, self.data)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            decision_file = root / 'decisions.json'
            write_json(decision_file, review)
            with patch('finalize.load_verified', return_value=(self.data, self.digest)):
                result = finalize(root, decision_file)
            self.assertFalse(result['contractdiff_executed'])
            exported = json.loads((root / 'reviewed/evaluation_inputs.json').read_text(encoding='utf-8'))
            n02 = next(p for p in exported['pairs'] if p['pair_id'] == 'N02')
            for cid in TARGETS:
                events = [e for e in n02['reviewed_events'] if e['review_item_id'] == cid]
                original = review['decisions'][cid]['events']
                self.assertEqual([e['event_id'] for e in events], [e['event_id'] for e in original])
                self.assertEqual([e['coverage'] for e in events], [e['coverage'] for e in original])
                self.assertTrue(all('semantic_review' not in e for e in events))
                self.assertFalse(next(c for p in result['pairs'] for c in p['reviewed_changes'] if c['change_id'] == cid)['needs_atomic_decomposition'])
            self.assertTrue((root / 'reviewed/semantic_reference.json').is_file())

    def test_final_gate_rejects_stale_source_locations_and_duplicate_event_ids(self):
        review = json.loads((ROOT / 'ai-review.json').read_text(encoding='utf-8'))
        bad = deepcopy(review)
        bad['decisions']['N02-C014']['events'][0]['old_location']['start'] += 1
        with self.assertRaisesRegex(ValueError, 'vị trí'):
            validate_review(self.data, self.digest, bad)
        bad = deepcopy(review)
        bad['decisions']['N02-C014']['events'].append(deepcopy(bad['decisions']['N02-C014']['events'][0]))
        with self.assertRaisesRegex(ValueError, 'ID sự kiện'):
            validate_review(self.data, self.digest, bad)


if __name__ == '__main__':
    unittest.main()
