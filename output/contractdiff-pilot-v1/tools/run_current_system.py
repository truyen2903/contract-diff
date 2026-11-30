"""Capture current application-service outputs on the frozen pilot, without tuning."""
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parents[1]
sys.path.insert(0, str(WORKSPACE))
from pilot_lib import load_verified, write_json


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def source_hashes():
    return {p.relative_to(WORKSPACE).as_posix(): sha(p.read_bytes())
            for p in sorted((WORKSPACE / 'app').rglob('*.py'))}


def canonical_input(pair, side, root=ROOT):
    stored = (root / pair[side + '_file']).read_text(encoding='utf-8')
    canonical = pair[side + '_text']
    if stored not in (canonical, canonical + '\n'):
        raise ValueError('Serialized text does not match frozen canonical input')
    return canonical


def run(folder):
    from app.core import config
    from app.engines.clause_aligner import ALIGNMENT_CONFIG
    from app.schemas.comparison import TextComparisonRequest
    from app.services.comparison_service import compare_text
    from app.services.structured_comparison_service import compare_structured_document, compare_structured_text

    dataset, digest = load_verified(ROOT)
    reviewed = ROOT / 'reviewed'
    labels = json.loads((reviewed / 'reviewed_labels.json').read_text(encoding='utf-8'))
    assert labels['dataset_sha256'] == digest
    author = (reviewed / 'author-submission.json').read_bytes()
    assert sha(author) == labels['decisions_sha256']
    folder.mkdir(parents=True, exist_ok=False)
    (folder / 'predictions').mkdir()
    code_hashes = source_hashes()
    policy = {
        'mode': 'PILOT_ONLY', 'scoring_target': 'text_change', 'semantic_fields_scored': False,
        'prediction_input': 'Full frozen old/new canonical text for each pair; no gold-region slicing or oracle alignment.',
        'primary_system': 'Current structured text application service, with unchanged default budgets and 30-second worker timeout.',
        'secondary_baseline': 'Current flat text application service, reported separately; never substituted for rejected structured runs.',
        'pdf_smoke': 'Three original full PDF pairs through the current PDF service; operational only, not scored against main-body-only text gold.',
        'region_detection': 'At least one non-whitespace source character touched by word-change evidence or a MOVED/RENUMBERED record within the frozen region.',
        'event_detection': 'At least one endpoint touched; diagnostic coverage only because gold granularity varies.',
        'paired_localization': 'For two-sided positive events, a single non-UNCHANGED structured row touches both annotated endpoints; diagnostic only, not alignment precision.',
        'unsupported_metrics': ['RQ1 tree F1', 'RQ2 alignment F1', 'uniform atomic-event precision/F1', 'semantic meaning accuracy', 'population false-positive rate'],
        'negative_control': 'T03 only; one case cannot estimate general specificity.',
        'no_retuning': True, 'scientific_eligible': False,
    }
    write_json(folder / 'evaluation-policy.json', policy)
    manifest = {
        'started_at': datetime.now(timezone.utc).isoformat(), 'dataset_sha256': digest,
        'decisions_sha256': sha(author), 'reviewed_labels_sha256': sha((reviewed / 'reviewed_labels.json').read_bytes()),
        'evaluation_inputs_sha256': sha((reviewed / 'evaluation_inputs.json').read_bytes()),
        'policy_sha256': sha((folder / 'evaluation-policy.json').read_bytes()),
        'runner_sha256': sha(Path(__file__).read_bytes()),
        'git_head': subprocess.check_output(['git','rev-parse','HEAD'], cwd=WORKSPACE, text=True).strip(),
        'tracked_worktree_status': subprocess.check_output(['git','status','--short','--untracked-files=no'], cwd=WORKSPACE, text=True),
        'tracked_diff_sha256': sha(subprocess.check_output(['git','diff','--binary','HEAD'], cwd=WORKSPACE)),
        'engine_source_sha256': code_hashes, 'alignment_config': ALIGNMENT_CONFIG,
        'limits': {k: v for k,v in vars(config).items() if k.isupper() and isinstance(v,(int,float,str))},
        'environment': {'python': sys.version, 'platform': platform.platform(),
                        'packages': {p:version(p) for p in ['fastapi','pydantic','pdfplumber','pytest']}},
        'engine_modified_for_evaluation': False, 'external_model_used_by_system': False,
        'label_status': labels['label_status'], 'human_reviewed_items': labels['human_reviewed_items'],
        'ai_reviewed_items': labels['ai_reviewed_items'], 'scientific_eligible': False,
    }
    write_json(folder / 'run-manifest.json', manifest)
    snapshot = folder / 'source_snapshot'
    for relative in code_hashes:
        target = snapshot / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((WORKSPACE / relative).read_bytes())
    (snapshot / 'requirements.txt').write_bytes((WORKSPACE / 'requirements.txt').read_bytes())

    outcomes = []

    def capture(mode, pair, call, inputs):
        started = time.perf_counter()
        item = {'mode': mode, 'pair_id': pair['pair_id'], 'inputs': inputs,
                'prediction_used_gold_labels': False, 'contractdiff_executed': True}
        try:
            result = call()
            item.update(status='SUCCESS', elapsed_seconds=time.perf_counter()-started,
                        result_file=f"predictions/{mode}-{pair['pair_id']}.json")
            write_json(folder / item['result_file'], result)
            item['result_sha256'] = sha((folder / item['result_file']).read_bytes())
            if 'alignments' in result:
                from collections import Counter
                item['alignment_count'] = len(result['alignments'])
                item['categories'] = dict(Counter(r['category'] for r in result['alignments']))
            else:
                item['word_change_count'] = len(result['changes'])
        except Exception as error:
            item.update(status='REJECTED_OR_FAILED', elapsed_seconds=time.perf_counter()-started,
                        exception_type=type(error).__name__, status_code=getattr(error,'status_code',None),
                        detail=getattr(error,'detail',str(error)))
        outcomes.append(item)
        write_json(folder / 'execution-results.json', outcomes)
        print(json.dumps(item, ensure_ascii=False), flush=True)

    for pair in dataset['pairs']:
        old, new = canonical_input(pair,'old'), canonical_input(pair,'new')
        TextComparisonRequest(old_text=old,new_text=new)
        inputs = {s: {'file':pair[s+'_file'],'file_sha256':sha((ROOT / pair[s+'_file']).read_bytes()),
                      'submitted_text_sha256':sha(t.encode('utf-8')),'characters':len(t),'serialization_lf_excluded':True}
                  for s,t in [('old',old),('new',new)]}
        capture('structured_text', pair, lambda: compare_structured_text(old,new), inputs)
        capture('flat_text', pair, lambda: compare_text(old,new), inputs)

    sources = {s['source_id']:s for s in dataset['sources']}
    for pair in dataset['pairs']:
        if not pair['kind'].startswith('NATURAL'):
            continue
        old_file, new_file = [ROOT / sources[pair[s+'_source']]['file'] for s in ['old','new']]
        inputs = {s: {'file':str(p.relative_to(ROOT)),'sha256':sha(p.read_bytes()),'scope':'FULL_ORIGINAL_PDF_NOT_CANONICAL_GOLD_SCOPE'}
                  for s,p in [('old',old_file),('new',new_file)]}
        def call():
            with old_file.open('rb') as a, new_file.open('rb') as b:
                return compare_structured_document(old_file.name,a,new_file.name,b)
        capture('original_pdf_smoke', pair, call, inputs)

    assert source_hashes() == code_hashes, 'Engine source changed during capture'
    assert sha((reviewed / 'author-submission.json').read_bytes()) == labels['decisions_sha256']
    manifest.update(finished_at=datetime.now(timezone.utc).isoformat(), contractdiff_executed=True,
                    prediction_files_sha256={p.relative_to(folder).as_posix():sha(p.read_bytes()) for p in (folder/'predictions').glob('*.json')})
    write_json(folder / 'run-manifest.json', manifest)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT/'evaluation/run-20261130-02')
    run(parser.parse_args().output)
