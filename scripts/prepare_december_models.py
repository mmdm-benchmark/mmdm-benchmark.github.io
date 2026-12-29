"""Prepare the website's December model additions from the verified consolidated results."""
import argparse, copy, gzip, json, math, sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from prepare_report_additions import read, sha, save, equivalent, fingerprint
from prepare_decisions_snapshot import aggregate, id_hash
from build_page import build_page
from supplemental_results import merge_supplements

SPEC = {
    'subq-snap-1.3': ('SubQ Snap 1.3', 'Subquadratic', '#287E75'),
    'sage2': ('Levanto Sage 2', 'Levanto', '#AF6453'),
    'jev-1.16': ('Jev 1.16', 'TypeSafe', '#694783'),
    'raven-1': ('LangChain Raven 1', 'LangChain', '#657083'),
    'nemotron-3.5-decision-8b': ('NVIDIA Nemotron 3.5 Decision 8B', 'NVIDIA', '#728744'),
    'gemini-decision-2': ('Gemini Decision 2', 'Google', '#306DAD'),
}
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source-root', type=Path, required=True)
parser.add_argument('--calibration-cache', type=Path, required=True)
parser.add_argument('--output-root', type=Path, default=Path(__file__).resolve().parents[1])
args = parser.parse_args()
src, out = args.source_root, args.output_root
research = src / 'research/benchmarks/mmdm_formal'
sys.path[:0] = [str(src/'eval/mmdm'), str(research/'sbf_v2_20261109')]
from mmdm_eval.common import actor, digest, valid_p, rows
from mmdm_eval.metrics import label_kind, score, summarize
import sbf

report_path = src / 'docs/reports/mmdm-v2-baselines-20261020/comparison.json'
report = read(report_path)
runs = {m['key'].removesuffix('-free'):m for m in report['models']}
data = read(out/'data/benchmark.json')
policy = read(out/'config/model-display.json')
balance = read(out/'data/multiselect-sbf.json')
dataset = src/'benchmarks/mmdm-v2/mmdm.jsonl'
dataset_hash = sha(dataset)
assert dataset_hash == report['dataset_sha256'] == data['dataset_sha256'] == balance['dataset_sha256']
assert sha(Path(sbf.__file__)) == balance['scorer_sha256'] == report['multichoice_sbf']['scorer_sha256']
assert sbf.VERSION == balance['metric_version'] == report['multichoice_sbf']['version']
inputs = {r['id']: r for r in rows(dataset)}
by_actor = {digest(actor(r)):i for i,r in inputs.items()}
assert len(inputs) == len(by_actor) == data['total'] == 5448
keys = {key:label_kind(r) for key,r in inputs.items()}
cache = json.loads(gzip.decompress(args.calibration_cache.read_bytes()))
points = cache['cached_points']
kinds = ('hard','soft')
base_ids = {k:set.intersection(*(set(p[k]) for key,p in points.items() if key!='random')) for k in kinds}
old_models = [m['id'] for m in data['models'] if m['id'] not in SPEC and m['id']!='random']
for model, preds in cache['prediction_top1'].items():
    assert cache['prediction_sha256'][model] == data['provenance']['supplemental_results'][model]['source_sha256']['predictions.jsonl']
    points[model] = {k:{i:(conf,inputs[i]['gold'][idx]) for i,(conf,idx) in preds.items() if keys[i]==k} for k in kinds}

def check_curve(actual, reference, label):
    equivalent({k:v for k,v in actual.items() if k!='bins'}, reference, label)
    assert len(reference['bins'])==len(actual['bins'])==10
    for x,y in zip(actual['bins'],reference['bins']):
        equivalent(x,y,label+'/bin/'+str(x['index']))

def collect(model, verify=False):
    m = runs[model]
    path = Path(m['source'])/'predictions.jsonl'
    if model=='wemm-release':
        assert m['result_origin']=='author_submission'
        path=research/'leaderboard_20261229/sources/wemm-predictions.jsonl'
    assert path.resolve().is_relative_to(research.resolve()), path
    assert sha(path)==report['multichoice_sbf']['models'][m['key']]['predictions_sha256'],model
    ps={k:{} for k in kinds}
    seen=set()
    values, sbfs=[],[]
    for rec in rows(path):
        i=by_actor[rec['actor_sha256']] if model=='wemm-release' else rec['id']
        assert i not in seen and i==by_actor[rec['actor_sha256']],(model,i)
        seen.add(i)
        r=inputs[i]
        if verify:
            values.append(score(r,rec))
        if not rec['ok'] or rec['mode']!='native':
            continue
        if keys[i]=='hard_set':
            if verify:
                correct=set(r['correct_option_ids'])
                pos=[j for j,o in enumerate(r['options']) if o['id'] in correct]
                sbfs.append(sbf.score(rec['probabilities'],pos)['sbf'])
            continue
        v=valid_p(rec['probabilities'],len(r['gold']))
        conf=max(v)
        winners=[j for j,a in enumerate(v) if abs(conf-a)<=1e-12]
        if len(winners)==1:
            ps[keys[i]][i]=(conf,r['gold'][winners[0]])
    points[model]=ps
    if verify:
        assert seen==inputs.keys()
        su=m['summary']
        equivalent(summarize(values),su['overall'],model)
        for c in data['categories']:
            cat=c['id']
            equivalent(summarize([v for v in values if v['category']==cat]),su['categories'][cat],model+'/'+cat)
        sb=report['multichoice_sbf']['models'][model]['all']
        assert len(sbfs)==sb['n'] and abs(math.fsum(sbfs)/len(sbfs)-sb['sbf'])<1e-12
        for k in kinds:
            check_curve(aggregate(ps[k],ps[k]),report['calibration']['views'][k]['models'][model]['all'],model+'/'+k)

for model in old_models:
    if model not in points: collect(model)
for k in kinds:
    for model in old_models:
        p=points[model][k]
        a=data['calibration']['views'][k]['models'][model]['all']
        check_curve(aggregate(p,p),a,model+'/'+k+'/all')
        base_ids[k].intersection_update(p)
    published=read(out/'data/supplemental/bison-1.json')['calibration'][k]
    assert id_hash(base_ids[k])==published['ids_sha256'],(k,len(base_ids[k]),published['common_n'])
    print('Restored',k,len(base_ids[k]),flush=True)
for model in SPEC:
    collect(model, True)
    print('Verified',model,flush=True)
new_ids = {k:base_ids[k].intersection(*(points[m][k] for m in SPEC)) for k in kinds}
print('Cohort sizes:', {k:len(ids) for k,ids in new_ids.items()},flush=True)
# Reuse the verified open-weight status and canonical model IDs recorded at evaluation.
catalog = read(research/'api_additions_20261223/catalog.json')
stamp = datetime.fromtimestamp(report['updated'], ZoneInfo('Asia/Hong_Kong'))
original = copy.deepcopy(data['calibration']['views'])
for kind,view in original.items():
    for key in SPEC:
        view['models'].pop(key,None)
    assert set(view['models'])==set(old_models)
    view.update(common_n=len(base_ids[kind]), ids_sha256=id_hash(base_ids[kind]))
    published=read(out/'data/supplemental/bison-1.json')['calibration'][kind]
    for key,stats in view['models'].items():
        target = published['model']['common'] if key=='bison-1' else published['existing_common'][key]
        check_curve(aggregate(points[key][kind],base_ids[kind]),target,key+'/'+kind+'/previous common')

for key,(name,provider,color) in SPEC.items():
    m=runs[key]
    assert m['processed']==5448 and m['status']['state']=='complete' and m['verification']=='passed'
    run=Path(m['source'])
    verification=read(run/'verification.json')
    hashes={p:sha(run/p) for p in ['predictions.jsonl','verification.json','identity.json','summary.json']}
    hashes['comparison.json']=sha(report_path)
    assert verification['state']=='passed' and verification['dataset_sha256']==dataset_hash
    assert verification['predictions_sha256']==hashes['predictions.jsonl']
    assert verification['identity_sha256']==hashes['identity.json']
    if 'summary_sha256' in verification:
        assert verification['summary_sha256']==hashes['summary.json']
    su=m['summary']
    assert su==read(run/'summary.json')
    identity=su['identity'].get('original',su['identity'])
    assert identity['model']==m['model'] and identity['dataset_sha256']==dataset_hash
    identity={k:identity[k] for k in ('model','endpoint','dataset_sha256','option_cap')}
    identity.update(expected_model=m['expected_model'],protocol=report['protocol'])
    summary=dict(identity=identity, planned=su['planned'],processed=su['processed'],pending=su['pending'],
                 overall=su['overall'],categories=su['categories'])
    card=catalog['google/gemini-decision-2' if key=='gemini-decision-2' else identity['model']]
    source='https://openrouter.ai/'+card['id'].removesuffix(':free')
    access='closed'
    size=None
    if card['is_open_weight']:
        assert key=='nemotron-3.5-decision-8b' and card['hugging_face_id']
        source='https://huggingface.co/'+card['hugging_face_id']
        access='open'
        size=8
    policy['models'][key]=dict(access=access,parameters_b=size,active_parameters_b=None,source=source,
        provider=provider,size_basis='reported model/backbone scale' if size else 'undisclosed',checked_at=stamp.date().isoformat())
    policy['model_colors'][key]=color
    completed=datetime.fromtimestamp(verification.get('verified_at',verification.get('at')),ZoneInfo('Asia/Hong_Kong'))
    calibration={}
    for kind,view in original.items():
        ids=new_ids[kind]
        p=points[key][kind]
        cohort=dict(base_common_n=view['common_n'],base_ids_sha256=view['ids_sha256'],
                    common_n=len(ids),ids_sha256=id_hash(ids),removed_from_common=view['common_n']-len(ids),
                    existing_common={mid:aggregate(points[mid][kind],ids) for mid in view['models']},
                    existing_all_sha256={mid:fingerprint(stats['all']) for mid,stats in view['models'].items()},
                    model=dict(common=aggregate(p,ids),all=aggregate(p,p)))
        calibration[kind]=cohort
        view['models'][key]=cohort['model']
        view.update(common_n=cohort['common_n'],ids_sha256=cohort['ids_sha256'])
    extra=dict(schema_version=1,id=key,name=name,color=color,completed_at=completed.isoformat(),
               dataset_sha256=dataset_hash,identity=identity,summary=summary,result_origin='benchmark_evaluation',
               verification=dict(passed=True,rows=5448,unique_actor_matches=5448,overall_and_categories_match=True),
               source_sha256=hashes,calibration=calibration)
    relative='data/supplemental/'+key+'.json'
    save(out/relative,extra)
    if relative not in policy['supplemental_results']:
        policy['supplemental_results'].append(relative)
    result=report['multichoice_sbf']['models'][key]['all']
    diag=dict(exact=su['overall']['hard_set'],native_balance=su['overall']['native_set_balance'])
    balance['models'][key]=dict(n=result['n'],mean=result['sbf'],diagnostics_sha256=fingerprint(diag))
    balance['supplemental_source_sha256'][key]=hashes['predictions.jsonl']

# When rebuilding, replay the snapshots in order, starting with the prior pinned cohort.
first_path=out/policy['supplemental_results'][0]
first=read(first_path)
for kind,ids in new_ids.items():
    allowed=first['calibration'][kind].setdefault('accepted_base_ids_sha256',[])
    if id_hash(ids) not in allowed:
        allowed.append(id_hash(ids))
save(first_path,first)
policy.update(checked_at=stamp.date().isoformat(),results_updated_at=stamp.isoformat())
save(out/'config/model-display.json',policy)
save(out/'data/multiselect-sbf.json',balance)
merge_supplements(data,out,policy)
assert len(data['models'])==len(set(m['id'] for m in data['models']))==len(old_models)+len(SPEC)+1
for kind,view in data['calibration']['views'].items():
    assert view['ids_sha256']==id_hash(new_ids[kind])
    for key,stats in view['models'].items():
        check_curve(aggregate(points[key][kind],new_ids[kind]),stats['common'],key+'/'+kind+'/final')
save(out/'data/benchmark.json',data)
save(out/'data/provenance.json',data['provenance'])
print('Built',len(data['models'])-1,'models plus random,',data['snapshot_time'],build_page(out),'bytes')
