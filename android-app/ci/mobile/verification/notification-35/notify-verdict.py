import json
import math
import os
import statistics
from pathlib import Path
root=Path('results')
rows=[json.loads(l) for l in (root/'optical-startup.jsonl').read_text().splitlines()]
consent=json.loads((root/'notification-choice.json').read_text())
ids=[r for r in rows if r['stage']=='identite']
if len(ids)!=1 or not ids[0]['digest']==ids[0]['computed']==os.environ['QA_SHA']:
    raise RuntimeError('Installed APK identity not verified')
if not consent.get('clicked') or consent.get('new_value') is not True or not consent.get('permission_window_closed'):
    raise RuntimeError('Required pre-series choice not observed')
def latency(values):
    values=sorted(round(v*1000) for v in values if v is not None)
    return {'n':len(values),'median_ms':statistics.median(values),'p95_ms':values[math.ceil(.95*len(values))-1],'max_ms':values[-1]} if values else {'n':0}
summary=dict(sha256=os.environ['QA_SHA'],cert_sha256=os.environ['QA_CERT'],edition=os.environ['QA_EDITION'],permission=consent,series={})
for mode in ['cold','warm']:
    group=[r for r in rows if r['stage']=='essai' and r['mode']==mode]
    valid=[r for r in group if r.get('precondition_verified')]
    touched=[r for r in valid if r['touch_s'] is not None]
    good=[r for r in touched if r['success'] and r.get('confirmed_s') is not None]
    summary['series'][mode]=dict(planned=30,unique=len({r['n'] for r in group}),recorded=len(group),precondition_verified=len(valid),button_pressed=len(touched),favorite_confirmed=len(good),first_touch=latency(r['touch_s'] for r in touched),confirmed=latency(r['confirmed_s'] for r in good))
(root/'permission-startup-verdict.json').write_text(json.dumps(summary,indent=2)+'\n')
if any(v['unique']!=30 or v['favorite_confirmed']!=30 for v in summary['series'].values()):
    raise RuntimeError('At least one real favorite was not confirmed')
