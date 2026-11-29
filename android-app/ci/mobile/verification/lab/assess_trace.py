import json
import os
from pathlib import Path
env=os.environ
out=Path('results');rows=[json.loads(x) for x in (out/'media-trials.jsonl').read_text().splitlines()]
trial=next((r for r in rows if r['task']=='lecture-double-capture'),None)
pix=list(out.glob('pixelcopy-*.json'));comp=list(out.glob('compositor-*.json'))
assert trial is not None and pix and comp,'A first opening with correlated observations is required'
events=json.loads(pix[0].read_text())['events']
copies=[e for e in events if e['e']==34 and e['mode']==1 and e['status']==0];native=[e for e in events if e['e']==33]
assert len(copies)>=2 and native, 'Missing direct SurfaceView samples or first-frame callback'
geo=json.loads(comp[0].read_text());assert any(v.get('native_snapshot',{}).get('relevant_layers') for v in geo), 'Missing SurfaceFlinger tree'
android=trial['optical'];rec=trial['console'];ref=[r['optical'][1] for r in trial['source_frames'] if r.get('optical') and r['optical'][0]=='A']
dark=(not android['ok'] and android.get('samples',0)>=5 and android.get('capture_missing',1)==0 and not any(r.get('marker') for r in rec) and len(rec)>=5 and len(set(ref))>=2 and trial['source_media_segments']>=5 and trial['same_pid'])
result={'verified_provenance':any(r['task']=='apk' and r['sha256']==env['EXPECTED_APK'] for r in rows),'reproduced':dark,'movement_android':android['ok'],'app_segments':trial['source_media_segments'],'independent_A_values':len(set(ref)),'surface_copy_count':len(copies),'surface_samples_A':[e['marker'] for e in copies if 0<=e['marker']<256]}
assert result['verified_provenance'];(out/'verdict-pixelcopy.json').write_text(json.dumps(result,indent=2))
print(result)
with open(env['GITHUB_OUTPUT'],'a') as f:print('reproduced='+('yes' if dark else 'no'),file=f)
