"""Small independent checks of the evaluation adapter, not production behavior."""
from pathlib import Path
import tempfile
import unittest

from run_current_system import canonical_input
from score_pilot_run import assess_event, duplicate_excerpt_groups, map_own_span, resolve_event_ranges, touches


class InputTests(unittest.TestCase):
    def test_only_the_recorded_serialization_newline_is_allowed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pair = {'old_file': 'old.txt', 'old_text': 'Điều 1.\nNội dung.'}
            for stored in (pair['old_text'], pair['old_text'] + '\n'):
                (root/'old.txt').write_text(stored, encoding='utf-8', newline='\n')
                self.assertEqual(canonical_input(pair, 'old', root), pair['old_text'])
            (root/'old.txt').write_text(pair['old_text'] + ' sửa', encoding='utf-8')
            with self.assertRaises(ValueError):
                canonical_input(pair, 'old', root)


class ScoringTests(unittest.TestCase):
    def test_overlap_requires_actual_non_whitespace_source_evidence(self):
        self.assertFalse(touches('a  b', [(1,3)], [(0,4)]))
        self.assertFalse(touches('abcd', [(0,2)], [(2,4)]))
        self.assertTrue(touches('abcd', [(0,2)], [(1,3)]))

    def test_noncontiguous_source_mapping_never_invents_exact_offsets(self):
        node={'source_segments':[{'own_start':0,'own_end':3,'raw_start':10,'raw_end':13,'raw_exact':True,'page':1},
                                 {'own_start':4,'own_end':7,'raw_start':20,'raw_end':23,'raw_exact':True,'page':1}]}
        self.assertEqual(map_own_span(node, {'start':1,'end':6}), ([(11,13),(20,22)],0))
        node['source_segments'][1]['raw_exact']=False
        self.assertEqual(map_own_span(node, {'start':1,'end':6}), ([(11,13)],1))

    def test_ambiguous_quotes_are_explicit_and_table_coordinates_resolve_repetition(self):
        pair={'old_text':'a a','new_text':'b','changes':[]}
        spans,status=resolve_event_ranges(pair,{}, {'old_quote':'a'},'old')
        self.assertEqual(spans,[]);self.assertEqual(status,'AMBIGUOUS')
        pair={'old_text':'1\t5\t5','old_table':[{'row_id':'R1','cells':['1','5','5']}]}
        spans,status=resolve_event_ranges(pair,{'table_coordinate':['R1',2]}, {'old_quote':'5'},'old')
        self.assertEqual(spans,[(4,5)]);self.assertEqual(status,'TABLE_COORDINATE')

    def test_two_different_records_cannot_fake_paired_endpoint_localization(self):
        rows=[{'category':'MODIFIED','old_marks':[(0,2)],'new_marks':[(0,2)]},
              {'category':'MODIFIED','old_marks':[(4,6)],'new_marks':[(4,6)]}]
        result=assess_event({'old':'abcdef','new':'uvwxyz'}, {'old':[(0,2)],'new':[(4,6)]},rows)
        self.assertTrue(result['any_endpoint_touched']);self.assertFalse(result['paired_record_endpoint_hit'])
        self.assertTrue(assess_event({'old':'abcdef','new':'uvwxyz'}, {'old':[(0,2)],'new':[(0,2)]},rows)['paired_record_endpoint_hit'])

    def test_duplicate_excerpts_are_audited_without_rewriting_the_frozen_labels(self):
        events=[{'review_item_id':'x','event_id':'a','old_quote':'old','new_quote':'new','labels':['MODIFIED']},
                {'review_item_id':'x','event_id':'b','old_quote':'old','new_quote':'new','labels':['FORMAT_ONLY']}]
        duplicates=duplicate_excerpt_groups(events)
        self.assertEqual(len(duplicates),1);self.assertEqual(duplicates[0]['event_ids'],['a','b'])
        self.assertEqual(len(events),2)


if __name__ == '__main__':
    unittest.main()
