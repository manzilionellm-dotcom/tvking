"""Require actual destination pixels, motion and audio in the final signed 7 MOTION binary."""
import json
import sys
from pathlib import Path
from frame_motion import forward

out=Path(sys.argv[1]);rows=[json.loads(l) for l in (out/'media-trials.jsonl').read_text().splitlines()]
phases={r['phase']:r for r in rows if r['task']=='api25-phase'}
trace=next(r for r in rows if r['task']=='api25-trace')
audio=next(r['audio'] for r in rows if r['task']=='api25-native-av')
labels={}
for phase,expected in [('pre','A'),('post-swipe','B'),('neutral-tap','B')]:
    pair=None;previous=None
    for row in trace['signals']:
        if row['phase']!=phase:continue
        marker=row['marker'] or row['dim']
        if not marker or marker[0]!=expected:
            previous=None;continue
        if previous and forward(previous[0],marker,row['t']-previous[1]):
            pair=[previous[0],marker];break
        previous=(marker,row['t'])
    labels[phase]=pair
summary={'display':labels,'B_audio_tone_pairs':audio['tone_pairs'].get('B',0),'sample_counts':{s:v['samples'] for s,v in phases.items()}}
(out/'surface-verdict.json').write_text(json.dumps(summary,indent=2)+'\n')
if not all(labels.values()) or summary['B_audio_tone_pairs']<2:raise SystemExit('Missing visible motion or destination sound')
