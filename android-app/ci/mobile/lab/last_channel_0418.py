"""Validate the last channel on both the HTTP fixture and the phone's composed picture."""
import json
import sys
from pathlib import Path
p=Path(sys.argv[1]); mode=sys.argv[2]
def read_events(name):
    q=p/name
    if not q.exists():return []
    return [json.loads(l) for l in q.read_text().splitlines()] if name.endswith('jsonl') else json.loads(q.read_text())
device=read_events('dlna-vpn.jsonl'); source=read_events('dlna-vpn-source.json')
def last(stage):
    return next((r for r in reversed(device) if r['stage']==stage),{})
remote=last('receiver-zap')
stop=last('remote-stop')
anchor=last('local-play-touch')
recv=last('phone-after-stop')
tstop=stop.get('t',float('inf')); touch=anchor.get('t',float('inf'))
post=[e for e in source if e['t']>=tstop and e.get('actor')=='phone' and e['event'] in ('slot-refused','slot-open')]
opened=[r.get('letter') for r in post if r['event']=='slot-open' and r['t']>=touch]
frames=recv.get('frames') or []
valid_motion=(len(frames)==2 and 0<(frames[1]-frames[0])%256<=126)
checks={
 'vpn_verified':last('android-vpn-state').get('verified') is True and last('android-vpn-state').get('android_vpn_transport') == (mode=='allow'),
 'receiver_A':last('receiver-image').get('channel')=='A',
 'receiver_B_after_next':remote.get('channel')=='B',
 'soap_stop_receiver_closed':stop.get('soap_stop') is True and stop.get('receiver_closed') is True,
 'zero_slots_before_local_play':last('local-return-begin').get('active_slots')==0,
 'visible_play':recv.get('visible_button_tapped') is True and 'visible signed Material' in anchor.get('method',''),
 'expected_B':recv.get('requested_last')=='B',
 'phone_picture_B':recv.get('correct') is True and recv.get('letter')=='B' and recv.get('ok') is True and valid_motion,
 'only_B_opened_from_visible_play':bool(opened) and set(opened)=={'B'} and set(recv.get('server_phone_open') or [])=={'B'},
 'no_A_requested_after_remote_stop':bool(post) and all(e.get('letter')=='B' for e in post)
}
data={'mode':mode,'passed':all(checks.values()),'checks':checks,'remote_frames':[last('receiver-image'),remote], 'last_remote_seconds_to_stop':round(stop['t']-remote['t'],3) if remote and stop else None,'local_play':anchor,'local_result':recv,'source_after_stop':[{'event':e['event'],'letter':e.get('letter'),'from_play_s':round(e['t']-touch,3) if anchor else None} for e in post]}
(p/'last-channel-strict.json').write_text(json.dumps(data,indent=2)+'\n')
print(json.dumps(checks))
raise SystemExit(0 if data['passed'] else 1)
