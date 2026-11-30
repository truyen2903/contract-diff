"""Text results survive only known B3 resource failures, never B2/corruption."""
from copy import deepcopy

import pytest
from pydantic import ValidationError

from app.engines import compact_alignment as compact
from app.engines.alignment_budget import AlignmentBudget, AlignmentBudgetError
from app.engines.clause_aligner import align_documents
from app.parsers.contract_parser import parse_contract_text
from app.schemas.alignment import StructuredComparisonResponse

OLD='Điều 1. Bàn giao\n1. Giá trị bàn giao là 100 USD trong 12 ngày.\n2. Các bên giữ hồ sơ.'
NEW='Điều 1. Bàn giao\n1. Giá trị bàn giao là 120 USD trong 15 ngày.\n2. Các bên giữ hồ sơ.'


def result(old=OLD,new=NEW,**kwargs):
    return compact.build_result(parse_contract_text(old),parse_contract_text(new),**kwargs)


@pytest.mark.parametrize('budget',[AlignmentBudget(max_b3_token_ops=1),AlignmentBudget(max_b3_entities=1),
                                   AlignmentBudget(max_b3_pair_candidates_total=0)])
def test_known_b3_limits_keep_text_and_publish_unassessed_rows(budget):
    old,new=parse_contract_text(OLD),parse_contract_text(NEW)
    expected=align_documents(old['nodes'],new['nodes'])
    a,b=compact.compact_document(old,'old'),compact.compact_document(new,'new')
    compact.add_local_changes(expected,{n['node_id']:n for n in a['nodes']},{n['node_id']:n for n in b['nodes']},AlignmentBudget())
    actual=compact.build_result(old,new,budget=budget)
    assert actual['semantic_stage']['status']=='INCOMPLETE_BUDGET'
    assert actual['semantic_stage']['error']['error_code']=='ALIGNMENT_BUDGET_EXCEEDED'
    assert actual['old_document']==a and actual['new_document']==b
    for before,after in zip(expected,actual['alignments']):
        for field in ('old_node_id','new_node_id','category','alignment_stage','parent_status','similarity_score',
                      'alignment_confidence','second_best_gap','alternative_candidates','word_changes'):
            assert before[field]==after[field]
        assert after['review_priority']=='UNASSESSED'
        assert after['needs_review'] and 'SEMANTIC_ANALYSIS_INCOMPLETE' in after['warnings']
        assert all(after[field]==[] for field in ('old_entities','new_entities','entity_deltas','semantic_signals'))
    StructuredComparisonResponse.model_validate(actual)


@pytest.mark.parametrize('entities',[20,70])
def test_b3_pairing_and_per_node_caps_are_explicit_partial_results(entities):
    old='Điều 1. Mức phí '+', '.join(f'{i+100} USD' for i in range(entities))+'.'
    new=old.replace('100 USD','200 USD')
    actual=result(old,new)
    assert actual['semantic_stage']['status']=='INCOMPLETE_BUDGET'
    assert actual['semantic_stage']['error']['error_code']=='RESULT_TOO_LARGE'
    assert any(r['word_changes'] for r in actual['alignments'])
    StructuredComparisonResponse.model_validate(actual)


def test_b2_limits_and_unexpected_semantic_errors_still_fail(monkeypatch):
    with pytest.raises(AlignmentBudgetError):
        result(budget=AlignmentBudget(max_score_work=1))
    with pytest.raises(AlignmentBudgetError):
        result(budget=AlignmentBudget(max_diff_total=1))
    def corrupt(*args):
        raise RuntimeError('unexpected extractor error')
    monkeypatch.setattr(compact,'add_semantic_entities',corrupt)
    with pytest.raises(RuntimeError,match='unexpected extractor'):
        result()


def test_schema_rejects_false_completion_low_priority_and_provisional_semantics():
    partial=result(budget=AlignmentBudget(max_b3_token_ops=1))
    for mutation in ('completion','priority','semantic','missing_reason'):
        bad=deepcopy(partial)
        if mutation=='completion':bad['semantic_stage']={'status':'COMPLETE','error':None}
        if mutation=='priority':bad['alignments'][0]['review_priority']='LOW'
        if mutation=='semantic':bad['alignments'][0]['semantic_signals']=['TEXT_EDIT']
        if mutation=='missing_reason':bad['semantic_stage']['error']=None
        with pytest.raises(ValidationError):
            StructuredComparisonResponse.model_validate(bad)


def test_completed_and_legacy_responses_are_still_accepted():
    complete=result()
    assert complete['semantic_stage']=={'status':'COMPLETE','error':None}
    assert any(r['entity_deltas'] for r in complete['alignments'])
    legacy=deepcopy(complete);legacy.pop('semantic_stage')
    assert StructuredComparisonResponse.model_validate(legacy).semantic_stage.status=='COMPLETE'
