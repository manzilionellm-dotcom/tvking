"""Retain synthetic programme counters, whitelisted window classes, and separate player/probe HTTP counts."""
import json,sys
from pathlib import Path
src,out=map(Path,sys.argv[1:3])
out.mkdir(exist_ok=True)
def read(name,many=False):
    p=src/name
    if not p.is_file():return [] if many else {}
    if not many:return json.loads(p.read_text())
    rows=[]
    for line in p.read_text().splitlines():
        try:rows.append(json.loads(line))
        except ValueError:pass
    return rows
rows=read('media-trials.jsonl',True)
def task(t): return next((r for r in rows if r.get('task')==t),{})
gesture=read('gesture.json')
if gesture:(out/'gesture.json').write_text(json.dumps(gesture,indent=2))
r=task('lecture-double-capture')
d=task('diagnostic-ouverture')
def limits(v):return {k:v[k] for k in ('ok','first_correct_ms','advancing_ms','first_frame','second_frame','samples','capture_missing','near_black_centre_samples') if k in v}
def focus(v):
    def label(x):
        a=str(x).lower()
        if 'tvking.lab/' in a:return 'LAB'
        if 'launcher' in a or 'quickstep' in a:return 'launcher'
        if 'systemui' in a or 'permissioncontroller' in a or 'android/' in a:return 'system'
        return 'other' if x else 'unknown'
    return {k:label(a) for k,a in v.items()}
source=[v.get('optical') for v in r.get('source_frames',[]) if v.get('optical') and v['optical'][0] in ('A','B')]
console=[v.get('marker') for v in r.get('console',[]) if v.get('marker') and v['marker'][0] in ('A','B')]
req=d.get('requests',[])
media=[q for q in req if q.get('source')=='A' and q.get('kind')=='segment' and q.get('status')==200]
sonde=len({v[1] for v in source if v[0]=='A'})>=2 and r.get('independent_http_ok',0)>0
strict=bool(gesture.get('actual_row_identified') and r.get('same_pid') and sonde and media)
front=read('window-classes.jsonl',True)
result={'version':'0.4.18-lab','api':35,'installed_sha256':task('pair-installed').get('installed') or task('apk').get('sha256'),
        'genuine_dispatch':bool(gesture),'observation_completed':bool(r),'source_confirmed':sonde,'qualified_trial':strict,
        'process_unchanged':r.get('same_pid'),'probe_http_2xx_A':r.get('independent_http_ok'),
        'player_A_http_2xx_total':r.get('source_http_ok'),'player_A_segment_200_in_window':len(media),
        'source_A_frames':[v[1] for v in source if v[0]=='A'],'display2_A_frames':[v[1] for v in console if v[0]=='A'],
        'display2_sample_count':len(r.get('console',[])),'display1_before_45s':limits(r.get('optical') or {}),
        'display1_until_70s':limits(r.get('late') or {}),'actual_observation_ms':d.get('observation_end_ms'),
        'initial_foreground':focus(d.get('initial_focus',{})),'final_foreground':focus(d.get('final_focus',{})),
        'foreground_samples':front,'intro_actions_count':len(d.get('intros',[])),
        'preparation_failure':any(x.get('task') in ('pair-setup-failure','cycle-catalogue-setup') for x in rows) and not gesture,
        'classification':'NOT_TESTED' if not strict else ('MOVING' if r.get('optical',{}).get('ok') or (r.get('late') or {}).get('ok') else 'NO_MOVING_A')}
(out/'receipt.json').write_text(json.dumps(result,indent=2)+'\n')
