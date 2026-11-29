"""Check whether the pending SOAP response was genuinely overtaken by user Stop."""
import json
import re
import shutil
import subprocess
from pathlib import Path
p=Path('results')
get=lambda f: p.joinpath(f)
def data(f):
    if not get(f).exists():return []
    return [json.loads(l) for l in get(f).read_text().splitlines()] if f.endswith('.jsonl') else json.loads(get(f).read_text())
ui=data('dlna-vpn.jsonl'); src=data('dlna-vpn-source.json')
def find(rows,k,v,**attrs):
    return next((r for r in rows if r.get(k)==v and all(r.get(a)==b for a,b in attrs.items())),{})
def src_event(n,**a):return find(src,'event',n,**a)
def gesture(n):return find(ui,'stage',n)
remoteA=src_event('receiver-frame',letter='A'); remoteB=src_event('receiver-frame',letter='B')
ar=src_event('race-playing-reply-sent',letter='A'); br=src_event('race-playing-reply-sent',letter='B')
hold=src_event('race-B-playing-held'); soap=src_event('race-stop-soap-received'); release=src_event('race-B-response-release')
sent=gesture('race-user-stop'); stop=gesture('remote-stop'); click=gesture('local-play-touch'); local=gesture('phone-after-stop'); identity=gesture('file')
post=[e for e in src if e.get('actor')=='phone' and e.get('t',0)>=soap.get('t',float('inf')) and e['event'] in ('slot-open','slot-refused')]
got=remoteA and remoteB and ar and hold and sent and soap and release
chron=bool(got) and ar['t']<remoteB['t']<=hold['t']<sent['t']<=soap['t']<=release['t'] and release.get('after_soap_stop') and (not br or br['t']>=soap['t'])
def moved(a,b):return isinstance(a,int) and isinstance(b,int) and 0<(b-a)%256<127
checks=dict(consistent_identity=bool(identity) and identity['sha256']==identity['installed_sha256'],
            A_received_and_acknowledged=bool(ar) and moved(remoteA.get('previous'),remoteA.get('frame')),
            B_received_before_ack=bool(hold) and moved(remoteB.get('previous'),remoteB.get('frame')),
            stop_overtook_B_playing_response=bool(chron),receiver_closed=stop.get('soap_stop') and stop.get('receiver_closed'),
            zero_slots_before_play=gesture('local-return-begin').get('active_slots')==0,
            visible_local_play='visible signed Material' in click.get('method',''),
            local_result_observed=local.get('ok') is True and len(local.get('frames') or [])==2 and moved(*local['frames']))
title=[]
screen=get('phone-play-allow.png')
if screen.is_file() and shutil.which('tesseract'):
    result=subprocess.run(['tesseract',str(screen),'stdout','--psm','11'],text=True,capture_output=True,timeout=15)
    title=re.findall(r'(?i)\bLAB\s*([AB])\b',result.stdout)
result=dict(checks=checks,ordered_scenario_observed=all(checks.values()),pre_play_title_candidates_from_ocr=title,pre_play_screenshot=screen.name if screen.is_file() else None,
  identity=identity,receiver_frames_A=[remoteA.get('previous'),remoteA.get('frame')],receiver_frames_B=[remoteB.get('previous'),remoteB.get('frame')],
  timeline={k:v.get('t') for k,v in [('A_playing_sent',ar),('B_motion',remoteB),('B_playing_held',hold),('user_stop',sent),('soap_stop_received',soap),('B_response_released',release),('B_playing_reply_sent',br),('visible_local_play',click),('local_result',local)]},
  local_result=local,opened_after_stop=[e['letter'] for e in post if e['event']=='slot-open'],refused_after_stop=[e['letter'] for e in post if e['event']=='slot-refused'])
get('controlled-race.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(checks))
if not result['ordered_scenario_observed']:raise SystemExit(1)
