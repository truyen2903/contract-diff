"""Lossless score-component reuse on independent development inputs."""
import pytest

from app.engines import clause_aligner as aligner
from app.engines.alignment_budget import AlignmentBudget
from app.engines.similarity import combine_scores
from app.parsers.contract_parser import parse_contract_text


def level():
    old=aligner.prepare(parse_contract_text('Điều 1. Bàn giao hồ sơ\n1. Đơn vị bàn giao bản vẽ.')['nodes'],'old')
    new=aligner.prepare(parse_contract_text('Điều 2. Bàn giao tài liệu\n1. Đơn vị bàn giao bản vẽ cập nhật.')['nodes'],'new')
    return aligner.MatchingLevel(old,new,aligner.ALIGNMENT_CONFIG,AlignmentBudget())


def test_pair_components_are_reused_but_position_is_recombined(monkeypatch):
    matching=level();u,v=matching.old_keys[0],matching.new_keys[0]
    lexical,title=aligner.lexical_similarity,aligner.title_similarity
    calls={'lexical':0,'title':0}
    def counted_lex(*args):
        calls['lexical']+=1
        return lexical(*args)
    def counted_title(*args):
        calls['title']+=1
        return title(*args)
    monkeypatch.setattr(aligner,'lexical_similarity',counted_lex)
    monkeypatch.setattr(aligner,'title_similarity',counted_title)
    local,lex=matching.score(u,v,.25,aligner.LOCAL)
    assert lex >= matching.config['tau_lex_floor']
    used=matching.budget.used['score_work']
    orphan,lex_again=matching.score(u,v,None,aligner.ORPHAN)
    moved,_=matching.score(u,v,.9,aligner.LOCAL)
    expected_title=title(matching.old[u]['title'],matching.new[v]['title'])
    assert local==combine_scores(lex,expected_title,.25)
    assert orphan==combine_scores(lex,expected_title,None)
    assert moved==combine_scores(lex,expected_title,.9)
    assert lex==lex_again
    assert calls=={'lexical':1,'title':1}
    assert matching.budget.used['score_work']==used


def test_lexically_ineligible_pairs_never_spend_title_work(monkeypatch):
    matching=level()
    monkeypatch.setattr(aligner,'lexical_similarity',lambda *args:0.01)
    monkeypatch.setattr(aligner,'title_similarity',lambda *args:pytest.fail('ineligible title was evaluated'))
    u,v=matching.old_keys[0],matching.new_keys[0]
    matching.assign([u],[v],aligner.ARTICLE)
    assert u not in matching.matches
    assert matching.alternatives(u,None)==[]


def test_request_caches_do_not_share_corpus_scores(monkeypatch):
    first,second=level(),level()
    calls=[]
    original=aligner.lexical_similarity
    monkeypatch.setattr(aligner,'lexical_similarity',lambda *args:(calls.append(1),original(*args))[1])
    for matching in (first,second):
        matching.score(matching.old_keys[0],matching.new_keys[0],None,aligner.ORPHAN)
    assert len(calls)==2
