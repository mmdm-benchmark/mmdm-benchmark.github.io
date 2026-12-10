"""Package the December 8 reports, using author-submitted WeMM predictions."""
import argparse
import copy
from datetime import datetime
import gzip
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from prepare_decisions_snapshot import aggregate, id_hash
from supplemental_results import merge_supplements
from build_page import build_page


def read(p):
    return json.loads(Path(p).read_text())


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def save(p, value):
    Path(p).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def equivalent(a, b, path=''):
    if isinstance(a, dict):
        for key in a:
            assert key in b, path + '/' + key
            equivalent(a[key], b[key], path + '/' + key)
    elif isinstance(a, (int, float)) and not isinstance(a, bool):
        assert b is not None and abs(a-b) < 1e-12, (path, a, b)
    else:
        assert a == b, (path, a, b)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ['source-root', 'artifact-root', 'point-cache', 'cohorts']:
        ap.add_argument('--' + name, type=Path, required=True)
    ap.add_argument('--output-root', type=Path, default=Path(__file__).resolve().parents[1])
    args = ap.parse_args()
    src, artifacts, out = args.source_root, args.artifact_root, args.output_root
    sys.path.insert(0, str(src/'eval/mmdm'))
    from mmdm_eval.common import actor, digest, valid_p
    from mmdm_eval.metrics import score, summarize, label_kind
    spec = importlib.util.spec_from_file_location('sbf_v2', src/'research/benchmarks/mmdm_formal/sbf_v2_20261109/sbf.py')
    sbf_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sbf_module)
    rows = {r['id']: r for r in map(json.loads, (src/'benchmarks/mmdm-v2/mmdm.jsonl').open())}
    actor_rows = {digest(actor(r)): r for r in rows.values()}
    assert len(rows) == len(actor_rows) == 5448
    data = read(out/'data/benchmark.json')
    policy = read(out/'config/model-display.json')
    sbf = read(out/'data/multiselect-sbf.json')
    assert sha(src/'benchmarks/mmdm-v2/mmdm.jsonl') == data['dataset_sha256']
    assert sha(src/'research/benchmarks/mmdm_formal/sbf_v2_20261109/sbf.py') == sbf['scorer_sha256']
    points = json.loads(gzip.decompress(args.point_cache.read_bytes()))
    cohorts = read(args.cohorts)
    original = copy.deepcopy(data['calibration']['views'])
    for kind, view in original.items():
        assert id_hash(cohorts['before'][kind]) == view['ids_sha256']
    report_path = src/'docs/reports/mmdm-api-additions-20261208/results.json'
    report = read(report_path)
    assert report['dataset_sha256'] == data['dataset_sha256']
    reports = {m['key']: m for m in report['models']}
    specs = [
        ('wemm-release', 'WeMM-Decision 27B', 'https://huggingface.co/tencent/WeMM-Decision-27B', 'open', 27, None, 'Tencent', '#AA7165'),
        ('d1.3-ultra', 'Liquid-d1.3-Ultra', 'https://openrouter.ai/liquid/d1.3-ultra', 'closed', None, None, 'Liquid AI', '#6D7448'),
        ('lingdt-decision-fast-1.0', 'LingDT Decision Fast 1.0', 'https://huggingface.co/antdigital-ai/LingDT-Decision-Fast-1.0', 'open', 7.9, 1.3, 'Ant Digital', '#9B647F'),
        ('groundhog-1', 'Baseten Groundhog 1', 'https://huggingface.co/baselabs/groundhog-1', 'open', 26, 4, 'Baseten', '#90704B'),
        ('bison-1', 'Baseten Bison 1', 'https://huggingface.co/baselabs/bison-1', 'open', 31, None, 'Baseten', '#4B7D7A'),
    ]
    # Restore the previously published cohort before building this ordered batch.
    new_ids = {x[0] for x in specs}
    for kind, view in original.items():
        for key in new_ids:
            view['models'].pop(key, None)
    validations = {}
    for key, name, url, access, size, active, provider, color in specs:
        if key == 'wemm-release':
            predpath = artifacts/'wemm-predictions.jsonl'
            summary_path = artifacts/'wemm-summary.json'
            summary = read(summary_path)
            audit_path = src/'docs/reports/wemm-submission-20261208/audit.json'
            audit = read(audit_path)
            assert audit['status'] == 'passed' and sha(predpath) == audit['submission_predictions_sha256']
            equivalent(audit['overall'], summary['overall'])
            equivalent(read(src/'docs/reports/wemm-submission-20261208/rescored-summary.json')['categories'], summary['categories'])
            identity = {k: summary['identity'][k] for k in ['model', 'expected_model', 'protocol', 'dataset_sha256', 'option_cap']}
            identity['endpoint'] = 'https://huggingface.co/datasets/Rover00/WeMM-Decision-27B-Eval-Results/tree/8f4c5b7b601155bb594fa10c4a3435e50de4faee/mmdm'
            identity['model_revision'] = '0c1a9f3bbeb78e5338bbfca719c0ffe97b79ff95'
            completed = datetime.fromtimestamp(audit['completed_at'], ZoneInfo('Asia/Hong_Kong')).isoformat()
            source_hashes = {'predictions.jsonl': sha(predpath), 'summary.json': sha(summary_path), 'audit.json': sha(audit_path)}
            origin = 'author_submission'
        else:
            entry = reports[key]
            assert entry['status']['state'] == 'complete' and entry['processed'] == 5448
            folder = 'lingdt_20261201' if key.startswith('lingdt') else 'api_additions_20261208'
            run = src/'research/benchmarks/mmdm_formal'/folder/'results'/key
            predpath = run/'predictions.jsonl'
            verification = read(run/'verification.json')
            assert verification['state'] == 'passed' and verification['predictions_sha256'] == sha(predpath)
            assert verification['identity_sha256'] == sha(run/'identity.json')
            identity = read(run/'identity.json')
            identity.setdefault('protocol', 'mmdm-state-head-tail-v1')
            summary = dict(identity=identity, planned=5448, processed=5448, pending=0,
                           overall=entry['summary'], categories=entry['categories'])
            completed = datetime.fromtimestamp(entry['status']['updated_at'], ZoneInfo('Asia/Hong_Kong')).isoformat()
            source_hashes = {'predictions.jsonl': sha(predpath), 'verification.json': sha(run/'verification.json'), 'identity.json': sha(run/'identity.json'), 'results.json': sha(report_path)}
            origin = 'benchmark_evaluation'
        latest = {r['id']: r for r in map(json.loads, predpath.open())}
        assert len(latest) == 5448
        values, balances, mapped = [], [], set()
        for rec in latest.values():
            row = actor_rows[rec['actor_sha256']] if key == 'wemm-release' else rows[rec['id']]
            assert digest(actor(row)) == rec['actor_sha256']
            assert row['id'] not in mapped
            mapped.add(row['id'])
            values.append(score(row, rec))
            if rec['ok'] and rec['mode'] == 'native' and label_kind(row) == 'hard_set':
                gold = set(row['correct_option_ids'])
                balances.append(sbf_module.score(rec['probabilities'], [i for i, o in enumerate(row['options']) if o['id'] in gold])['sbf'])
        recomputed = summarize(values)
        equivalent(recomputed, summary['overall'], key+'/overall')
        for cat in data['categories']:
            equivalent(summarize([v for v in values if v['category'] == cat['id']]), summary['categories'][cat['id']], key+'/'+cat['id'])
        sbf_value = dict(n=len(balances), mean=math.fsum(balances)/len(balances))
        if key != 'wemm-release':
            equivalent(sbf_value, reports[key]['summary']['sbf'])
            for kind in ['hard', 'soft']:
                actual = aggregate(points[key][kind], points[key][kind])
                expected = reports[key]['calibration'][kind]
                assert actual['n'] == expected['n'] and actual['ids_sha256'] == expected['ids_sha256']
                for a, b in zip(actual['bins'], expected['bins']):
                    assert a['n'] == b['n']
                    if a['n']:
                        assert abs(a['confidence']-b['confidence']) < 1e-12 and abs(a['target']-b['target']) < 1e-12
        calibration = {}
        for kind, view in original.items():
            ids = cohorts['after'][kind]
            assert set(ids) <= set(points[key][kind])
            calibration[kind] = dict(base_common_n=view['common_n'], base_ids_sha256=view['ids_sha256'],
                common_n=len(ids), ids_sha256=id_hash(ids), removed_from_common=view['common_n']-len(ids),
                existing_common={mid: aggregate(points[mid][kind], ids) for mid in view['models']},
                existing_all_sha256={mid: fingerprint(stats['all']) for mid, stats in view['models'].items()},
                model=dict(common=aggregate(points[key][kind], ids), all=aggregate(points[key][kind], points[key][kind])))
            for mid, stats in view['models'].items():
                stats['common'] = calibration[kind]['existing_common'][mid]
            view['models'][key] = calibration[kind]['model']
            view['common_n'], view['ids_sha256'] = len(ids), id_hash(ids)
        metadata = dict(access=access, parameters_b=size, active_parameters_b=active, source=url,
                        provider=provider, size_basis='reported model/backbone scale' if size else 'undisclosed', checked_at='2026-12-09')
        if key == 'wemm-release':
            metadata['verified_revision'] = identity['model_revision']
            metadata['result_origin'] = origin
        policy['models'][key] = metadata
        policy.setdefault('model_colors', {})[key] = color
        extra = dict(schema_version=1, id=key, name=name, color=color, completed_at=completed,
                     dataset_sha256=data['dataset_sha256'], identity=identity, summary=summary,
                     result_origin=origin, verification=dict(passed=True, rows=5448, unique_actor_matches=5448,
                     overall_and_categories_match=True), source_sha256=source_hashes, calibration=calibration)
        if key == 'wemm-release':
            extra['dataset_alignment'] = dict(passed=True, source_sha256=identity['dataset_sha256'],
                target_sha256=data['dataset_sha256'], rows=5448, method='unique original actor hash; all per-category and overall scores reproduced')
        relative = 'data/supplemental/'+key+'.json'
        save(out/relative, extra)
        if relative not in policy['supplemental_results']:
            policy['supplemental_results'].append(relative)
        diagnostics = dict(exact=summary['overall']['hard_set'], native_balance=summary['overall']['native_set_balance'])
        sbf['models'][key] = dict(**sbf_value, diagnostics_sha256=fingerprint(diagnostics))
        sbf.setdefault('supplemental_source_sha256', {})[key] = source_hashes['predictions.jsonl']
        validations[key] = dict(origin=origin, rows=5448, metrics=dict(single=summary['overall']['hard_single']['accuracy_all'],
            set=summary['overall']['hard_set']['accuracy_all'], soft=summary['overall']['soft_brier']['mean']), sbf=sbf_value)
    policy.setdefault('display_names', {})['wemm'] = 'WeMM-Decision 27B Preview'
    policy['representative_models'] = ['jev', 'pplx-decider-v1.3', 'microsoft-decision-1.1', 'gemini-decision-1', 'lightdecision-1-27b', 'wemm-release']
    policy['results_updated_at'] = datetime.now(ZoneInfo('Asia/Hong_Kong')).isoformat()
    policy['checked_at'] = '2026-12-09'
    # The first imported snapshot can replay from the fully packaged final cohort.
    first_path = out/policy['supplemental_results'][0]
    first = read(first_path)
    for kind, ids in cohorts['after'].items():
        hashes = first['calibration'][kind].setdefault('accepted_base_ids_sha256', [])
        if id_hash(ids) not in hashes:
            hashes.append(id_hash(ids))
    save(first_path, first)
    save(out/'config/model-display.json', policy)
    save(out/'data/multiselect-sbf.json', sbf)
    merge_supplements(data, out, policy)
    save(out/'data/benchmark.json', data)
    save(out/'data/provenance.json', data['provenance'])
    build_page(out)
    print(json.dumps(dict(models=validations, total_public_models=len(data['models'])-1,
                         shared_cohorts={k:len(v) for k,v in cohorts['after'].items()}), indent=2))


if __name__ == '__main__':
    main()
