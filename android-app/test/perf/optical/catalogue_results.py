"""Count observed import outcomes from all supplied workflow proofs."""
from pathlib import Path
import json
import argparse
parser=argparse.ArgumentParser()
parser.add_argument("evidence",type=Path)
args=parser.parse_args()
base=args.evidence
rows={}
for p in sorted(base.rglob('catalogue-trial.json')):
 group=p.parent.name.split('visible-import-')[-1]
 if group==p.parent.name:continue
 events=json.loads(p.read_text())
 r=rows.setdefault(group,{'attempts':0,'submitted':0,'selectable':[],'motion':0,'complete':[]})
 r['attempts']+=1
 start=next((e['host_monotonic_ns'] for e in events if e['name']=='submit'),None)
 if start is None:continue
 r['submitted']+=1
 confirmed_at=None
 for e in events:
  t=(e['host_monotonic_ns']-start)/1e9
  if e['name']=='first selectable':r['selectable'].append(t)
  if e['name']=='first source sampled':
   frames=[o['marker']['frame'] for o in e['witnesses'] if o['marker'] and o['marker']['channel']==1]
   if len(frames)>=3 and frames==sorted(set(frames)):r['motion']+=1
  if e['name']=='persisted count sampled' and e.get('complete'):confirmed_at=t
 series=p.with_name('catalogue-count-series.json')
 if series.is_file():
  log=json.loads(series.read_text())
  success=next((v for v in log['samples'] if v.get('complete')),None)
  if success:
   point=(success['end_ns']-log['submit_ns'])/1e9
   confirmed_at=point if confirmed_at is None else min(confirmed_at,point)
 if confirmed_at is not None:r['complete'].append(confirmed_at)

print(json.dumps(rows,indent=2,ensure_ascii=False))
