"""Diagnostic text-change coverage; deliberately not RQ1/RQ2/event F1."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

from pilot_lib import load_verified, write_json

ROOT = Path(__file__).resolve().parents[1]


def touches(text, targets, evidence):
    return any(a < d and c < b and text[max(a,c):min(b,d)].strip()
               for a,b in targets for c,d in evidence)


def map_own_span(node, span):
    ranges, skipped = [], 0
    if span is None:
        return ranges, skipped
    for segment in node['source_segments']:
        a,b=max(span['start'],segment['own_start']),min(span['end'],segment['own_end'])
        if a >= b:
            continue
        if not segment['raw_exact'] or segment['page'] != 1:
            skipped += 1
            continue
        ranges.append((segment['raw_start']+a-segment['own_start'],segment['raw_start']+b-segment['own_start']))
    return ranges, skipped


def occurrences(text, quote, scope=None):
    if not quote:
        return []
    start, stop = scope or (0,len(text))
    found = []
    while start < stop:
        at = text.find(quote,start,stop)
        if at < 0:
            break
        found.append((at,at+len(quote)))
        start = at+1
    return found


def unit_range(pair, change, side):
    if side+'_range' not in change:
        return None
    a,b=change[side+'_range']
    lines=pair[side+'_text'].splitlines(keepends=True)
    start=sum(map(len,lines[:a]))
    end=sum(map(len,lines[:b]))
    if b > a and end and pair[side+'_text'][end-1:end] == '\n':
        end -= 1
    return start,end


def resolve_event_ranges(pair, change, event, side):
    text, quote = pair[side+'_text'],event.get(side+'_quote','')
    if not quote:
        return [],'EMPTY_SIDE'
    location=event.get(side+'_location')
    if location:
        assert text[location['start']:location['end']] == quote
        return [(location['start'],location['end'])],'EXPLICIT_LOCATION'
    coordinate=change.get('table_coordinate')
    if coordinate and pair.get(side+'_table'):
        row_id,column=coordinate
        row=next(r for r in pair[side+'_table'] if r['row_id']==row_id)
        anchors=occurrences(text,'\t'.join(row['cells']))
        if len(anchors)==1:
            start=anchors[0][0]+sum(len(cell)+1 for cell in row['cells'][:column])
            inside=occurrences(text,quote,(start,start+len(row['cells'][column])))
            if len(inside)==1:
                return inside,'TABLE_COORDINATE'
    scoped=unit_range(pair,change,side)
    found=occurrences(text,quote,scoped)
    if not found and scoped:
        found=occurrences(text,quote)
    return (found,'UNIQUE_QUOTE') if len(found)==1 else ([], 'AMBIGUOUS' if found else 'NOT_FOUND')


def assess_event(texts, ranges, rows):
    hits={s:any(touches(texts[s],ranges[s],r[s+'_marks']) for r in rows) for s in ('old','new')}
    paired=bool(ranges['old'] and ranges['new']) and any(
        touches(texts['old'],ranges['old'],r['old_marks']) and touches(texts['new'],ranges['new'],r['new_marks']) for r in rows)
    return {'old_endpoint_touched':hits['old'],'new_endpoint_touched':hits['new'],
            'any_endpoint_touched':any(hits.values()),'paired_record_endpoint_hit':paired}


def duplicate_excerpt_groups(events):
    groups=defaultdict(list)
    for event in events:
        groups[(event['review_item_id'],event['old_quote'],event['new_quote'])].append(event)
    return [{'review_item_id':key[0],'event_ids':[e['event_id'] for e in group],
             'labels':[e['labels'] for e in group], 'same_endpoints':True}
            for key,group in groups.items() if len(group)>1]


def prediction_rows(result, mode):
    rows=[]
    if mode=='flat_text':
        for i,change in enumerate(result['changes']):
            row={'prediction_id':f'flat-{i+1}','category':change['type'],'opcodes':[]}
            for side in ('old','new'):
                span=change[side+'_span']
                row[side+'_marks']=[(span['start'],span['end'])] if span else []
            row['opcodes']=[{s+'_marks':row[s+'_marks'] for s in ('old','new')}]
            rows.append(row)
        return rows,0
    nodes={s:{n['node_id']:n for n in result[s+'_document']['nodes']} for s in ('old','new')}
    skipped=0
    for i,alignment in enumerate(result['alignments']):
        if alignment['category']=='UNCHANGED':
            continue
        row={'prediction_id':f'row-{i+1}','category':alignment['category'], 'node_type':alignment['node_type'],
             'semantic_signals':alignment['semantic_signals'],'old_marks':[],'new_marks':[],'opcodes':[]}
        for change in alignment['word_changes']:
            opcode={}
            for side in ('old','new'):
                node=nodes[side].get(alignment[side+'_node_id'])
                marks,omitted=map_own_span(node,change[side+'_span']) if node else ([],0)
                skipped+=omitted;row[side+'_marks'].extend(marks);opcode[side+'_marks']=marks
            row['opcodes'].append(opcode)
        if alignment['category'] in ('MOVED','MOVED_AND_MODIFIED','RENUMBERED'):
            for side in ('old','new'):
                node=nodes[side].get(alignment[side+'_node_id'])
                if node:
                    marks,omitted=map_own_span(node,{'start':0,'end':len(node['own_text'])})
                    skipped+=omitted;row[side+'_marks'].extend(marks)
        rows.append(row)
    return rows,skipped


def coverage_summary(records):
    positive=[r for r in records if r['text_changed']]
    available=[r for r in positive if r['output_available']]
    anchored=[r for r in available if r['anchor_resolved']]
    paired=[r for r in anchored if r['paired_eligible']]
    return {'positive_reference_items':len(positive),'positive_items_with_successful_output':len(available),
            'positive_items_with_resolved_anchors':len(anchored),
            'positive_items_touched':sum(r.get('any_endpoint_touched',False) for r in positive),
            'paired_eligible_items_with_output':len(paired),
            'paired_record_endpoint_hits':sum(r.get('paired_record_endpoint_hit',False) for r in paired),
            'unserved_positive_items':len(positive)-len(available),
            'unresolved_positive_anchors_with_output':len(available)-len(anchored),
            'negative_reference_items':sum(not r['text_changed'] for r in records),
            'negative_items_with_output':sum(not r['text_changed'] and r['output_available'] for r in records),
            'negative_items_touched':sum(not r['text_changed'] and r.get('any_endpoint_touched',False) for r in records)}


def score(folder):
    dataset,digest=load_verified(ROOT)
    labels=json.loads((ROOT/'reviewed/reviewed_labels.json').read_text(encoding='utf-8'))
    manifest=json.loads((folder/'run-manifest.json').read_text(encoding='utf-8'))
    assert manifest['dataset_sha256']==digest
    for name,expected in manifest['prediction_files_sha256'].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==expected
    assert hashlib.sha256((ROOT/'reviewed/reviewed_labels.json').read_bytes()).hexdigest()==manifest['reviewed_labels_sha256']
    outcomes=json.loads((folder/'execution-results.json').read_text(encoding='utf-8'))
    jobs={(x['mode'],x['pair_id']):x for x in outcomes}
    reviewed={p['pair_id']:p for p in labels['pairs']}
    event_results=[];region_results=[];pair_results=[];raw_references=[];table=[]
    for pair in dataset['pairs']:
        records={c['change_id']:c for c in reviewed[pair['pair_id']]['reviewed_changes']}
        texts={s:pair[s+'_text'] for s in ('old','new')}
        references=[]
        for change in pair['changes']:
            record=records[change['change_id']]
            for index,event in enumerate(record['events']):
                ranges={};anchor_status={}
                for side in ('old','new'):
                    ranges[side],anchor_status[side]=resolve_event_ranges(pair,change,event,side)
                reference={'pair_id':pair['pair_id'],'review_item_id':change['change_id'],
                           'event_id':event.get('event_id') or f"{change['change_id']}-L{index+1:03d}",
                           'labels':event['labels'],'text_changed':event['text_changed'],'review_origin':record['review_origin'],
                           'case_kind':'NATURAL' if pair['kind'].startswith('NATURAL') else 'CONTROLLED_TABLE',
                           'description':event['description'],'ranges':ranges,'anchor_status':anchor_status,
                           'old_quote':event['old_quote'],'new_quote':event['new_quote'],
                           'coverage':event.get('coverage'), 'context_only_sides':event.get('context_only_sides',[])}
                references.append(reference);raw_references.append(reference)
        for mode in ('structured_text','flat_text'):
            job=jobs[mode,pair['pair_id']]
            available=job['status']=='SUCCESS'
            result=json.loads((folder/job['result_file']).read_text(encoding='utf-8')) if available else None
            predictions,skipped=prediction_rows(result,mode) if available else ([],0)
            write_json(folder/f"{mode}-{pair['pair_id']}-source-evidence.json", {'exact_source_only':True,'skipped_inexact_segments':skipped,'rows':predictions})
            for reference in references:
                item={k:v for k,v in reference.items() if k not in ('old_quote','new_quote','coverage')}
                item.update(mode=mode,output_available=available,
                            anchor_resolved=all(x not in ('AMBIGUOUS','NOT_FOUND') for x in reference['anchor_status'].values()),
                            paired_eligible=bool(reference['ranges']['old'] and reference['ranges']['new']))
                if available and item['anchor_resolved']:
                    scoring_ranges=reference['ranges']
                    if reference['coverage'] is not None:
                        scoring_ranges={s:[(p['start'],p['end']) for p in reference['coverage'][s]] for s in ('old','new')}
                    item.update(assess_event(texts,scoring_ranges,predictions))
                    item['paired_record_endpoint_hit']=assess_event(texts,reference['ranges'],predictions)['paired_record_endpoint_hit']
                    item['evidence_rows']=[p['prediction_id'] for p in predictions if any(touches(texts[s],scoring_ranges[s],p[s+'_marks']) for s in ('old','new'))]
                event_results.append(item)
                if pair['pair_id']=='T01':
                    both=available and item.get('old_endpoint_touched',False) and item.get('new_endpoint_touched',False)
                    opcode_pair=available and any(assess_event(texts,reference['ranges'],p['opcodes'])['paired_record_endpoint_hit'] for p in predictions)
                    table.append({'mode':mode,'review_item_id':reference['review_item_id'],'labels':reference['labels'],
                                  'both_endpoint_values_highlighted':both,'single_diff_opcode_has_both_endpoints':opcode_pair,
                                  'native_cell_or_row_relation_available':False,
                                  'note':'Diagnostic source overlap, not proof of correct cell/row alignment.'})
            for change in pair['changes']:
                record=records[change['change_id']]
                ranges={}
                for side in ('old','new'):
                    interval=unit_range(pair,change,side)
                    ranges[side]=[interval] if interval and interval[0]<interval[1] else resolve_event_ranges(pair,change,{side+'_quote':change[side+'_text']},side)[0]
                item={'mode':mode,'pair_id':pair['pair_id'],'review_item_id':change['change_id'],'review_origin':record['review_origin'],
                      'case_kind':'NATURAL' if pair['kind'].startswith('NATURAL') else 'CONTROLLED_TABLE',
                      'text_changed':any(e['text_changed'] for e in record['events']),'output_available':available,
                      'anchor_resolved':True,'paired_eligible':bool(ranges['old'] and ranges['new'])}
                if available:
                    item.update(assess_event(texts,ranges,predictions))
                region_results.append(item)
            expected=any(e['text_changed'] for c in reviewed[pair['pair_id']]['reviewed_changes'] for e in c['events'])
            predicted=bool(predictions) if available else None
            pair_results.append({'mode':mode,'pair_id':pair['pair_id'],'case_kind':'NATURAL' if pair['kind'].startswith('NATURAL') else 'CONTROLLED_TABLE',
                                 'output_available':available,'expected_text_change':expected,'predicted_text_change':predicted,
                                 'correct_pair_verdict':predicted==expected if available else None,
                                 'elapsed_seconds':job['elapsed_seconds'],'skipped_inexact_segments':skipped,'error':job.get('detail')})

    duplicates=duplicate_excerpt_groups(raw_references)
    audit={'raw_reference_event_count':len(raw_references),'unique_excerpt_groups':len(raw_references)-sum(len(x['event_ids'])-1 for x in duplicates),
           'duplicate_excerpt_groups':duplicates, 'frozen_labels_changed':False,
           'note':'Repeated endpoints are reported explicitly; raw coverage is not an atomic-event metric. No label was silently removed or rewritten.'}
    summary={'dataset_sha256':digest,'decisions_sha256':manifest['decisions_sha256'],'scoring_target':'text_change',
             'semantic_fields_scored':False,'contractdiff_executed':True,'scientific_eligible':False,
             'label_status':labels['label_status'],'human_reviewed_regions':labels['human_reviewed_items'],'ai_reviewed_regions':labels['ai_reviewed_items'],
             'label_quality_audit':audit,'pairs':pair_results,'modes':{},
             'pdf_smoke':[o for o in outcomes if o['mode']=='original_pdf_smoke'],
             'not_measured':['RQ1_F1','RQ2_F1','atomic_event_F1','semantic_accuracy','general_false_positive_rate']}
    for mode in ('structured_text','flat_text'):
        regions=[x for x in region_results if x['mode']==mode]
        events=[x for x in event_results if x['mode']==mode]
        pairs=[x for x in pair_results if x['mode']==mode]
        summary['modes'][mode]={'successful_pairs':sum(p['output_available'] for p in pairs),'total_pairs':len(pairs),
                               'correct_pair_verdicts_among_successful':sum(p['correct_pair_verdict'] is True for p in pairs),
                               'region_diagnostic':coverage_summary(regions),'event_diagnostic':coverage_summary(events),
                               'regions_by_origin':{k:coverage_summary([x for x in regions if x['review_origin']==k]) for k in ('human','ai')},
                               'regions_by_kind':{k:coverage_summary([x for x in regions if x['case_kind']==k]) for k in ('NATURAL','CONTROLLED_TABLE')}}
    write_json(folder/'label-quality-audit.json',audit)
    write_json(folder/'event-diagnostics.json',event_results)
    write_json(folder/'region-diagnostics.json',region_results)
    write_json(folder/'table-diagnostics.json',table)
    write_json(folder/'evaluation-summary.json',summary)
    write_json(folder/'scorer-provenance.json',{'source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                                             'policy_sha256':manifest['policy_sha256'],'uses_predicted_output_to_modify_gold':False})
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return summary


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'evaluation/run-20261130-02')
    score(parser.parse_args().run)
