import json,sys
from strict_cast import proven_return
from pathlib import Path
out=Path(sys.argv[1])
def rows(path):
    return [json.loads(s) for s in path.read_text().splitlines() if s] if path.exists() else []
single=rows(out/'one-install.jsonl')
media=[v for p in out.glob('*.jsonl') if p.name not in ('one-install.jsonl','dlna-vpn.jsonl') for v in rows(p)]
cast=rows(out/'dlna-vpn.jsonl')
passed={
    'same_installation_all_phases':{x['stage'] for x in single}>={'first-install','before-media','after-media','before-cast','after-cast'},
    'home':any(x['stage']=='home-touch' and x.get('passed') for x in single),
    'zap_B_optical_and_tone':any(x['stage']=='one-zap' and x.get('letter')=='B' and x.get('passed') for x in single),
    'recorded_single_public_file':any(x.get('task')=='REC' and x.get('public_items')==1 for x in media),
    'same_bytes_moving_after_reboot':any(x.get('task')=='device-reboot-play' and x.get('matched') and x.get('viewer_advancing',{}).get('ok') for x in media),
    'cast_visible_software_receiver':any(x.get('stage')=='receiver-image' and x.get('channel')=='A' for x in cast),
    'phone_return_after_stop':proven_return(cast, json.loads((out/'dlna-vpn-source.json').read_text()) if (out/'dlna-vpn-source.json').exists() else []),
}
(out/'one-install-verdict.json').write_text(json.dumps(passed,indent=2));print(passed)
raise SystemExit(0 if all(passed.values()) else 1)
