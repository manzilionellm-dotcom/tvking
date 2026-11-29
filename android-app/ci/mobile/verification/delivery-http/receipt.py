"""Export only metrics from known fields. Raw traces, URLs and identifiers stay on the runner."""
import json
import re
import sys
from pathlib import Path

source, output = map(Path, sys.argv[1:3])
output.mkdir(parents=True, exist_ok=True)
def read(name, default):
    try:
        return json.loads((source / name).read_text())
    except (ValueError, OSError):
        return default

def events(name):
    if not (source / name).is_file():
        return []
    result = []
    for line in (source/name).read_text().splitlines():
        try:
            result.append(json.loads(line))
        except ValueError:
            pass
    return result

def safe(value):
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value,str):
        if value in ('A', 'B', 'h264', 'aac', 'start', 'stop') or re.fullmatch('[0-9a-f]{64}',value):
            return value
    if isinstance(value,list):
        return [safe(x) for x in value]
    return None

def pick(item, keys):
    return {k:safe(item[k]) for k in keys.split() if k in item}

http = read('android-http-identity.json', {})
server = read('http-relay-receipt.json', {})
install = read('android-delivery-install.json', {})
route = events('one-install.jsonl')
media = events('media-trials.jsonl')
dlna = events('dlna-vpn.jsonl')
stamps = [row for row in route if row.get('token')]
continuity = len(stamps)>=2 and all(row.get('token')==stamps[0]['token'] and row.get('stamps')==stamps[0]['stamps'] for row in stamps)
verdict = read('one-install-verdict.json', {})
metrics = []
for row in route:
    stage = row.get('stage')
    if stage == 'home-touch':
        metrics.append({'stage':stage,**pick(row,'passed response_ms touch_confirmation_ms')})
    if stage == 'local-ts-A':
        metrics.append({'stage':stage,**pick(row,'first_tone_ms accepted_A'),'observed':pick(row.get('observed',{}),'previous frame channel')})
    if stage == 'one-zap':
        metrics.append({'stage':stage,**pick(row,'passed previous letter first_server_open_ms first_new_B_server_ms tone_ms baseline_A_motion baseline_A_frames baseline_A_tone_ms'),'image':pick(row.get('image',{}),'ok first_frame second_frame first_correct_ms advancing_ms')})
for row in media:
    stage = row.get('task')
    if stage in ('REC','rec-action','public-file-analysis','device-reboot-play'):
        record = {'stage':stage,**pick(row,'action requested_s wall_s duration_s stop_to_mediastore_s stop_dispatch_ms matched sha256 public_items')}
        if stage=='public-file-analysis':
            for key in ['audio','video']:
                code=row.get(key)
                record[key]=safe(code.get('codec_name')) if isinstance(code,dict) else safe(code)
        if stage=='device-reboot-play':
            record['read_bytes']=[x[0] for x in row.get('read_checks',[]) if x and type(x[0]) is int]
            record['gallery']=pick(row.get('viewer_advancing',{}),'ok last_two programme')
        metrics.append(record)
for row in dlna:
    stage = row.get('stage')
    if stage in ('receiver-image','receiver-zap','remote-stop','phone-after-stop'):
        metrics.append({'stage':stage,**pick(row,'channel frame touch_to_receiver_advancing_ms soap_stop receiver_closed remaining_slots ok letter correct frames visible_button_tapped server_phone_open elapsed_ms')})
for row in route:
    stage=row.get('stage')
    if stage in ('cast-preparation-row','cast-preparation-touch'):
        metrics.append({'stage':stage,**pick(row,'expected_visible dispatched')})
for row in dlna:
    stage=row.get('stage')
    if stage in ('ssdp-loopback','android-vpn-state','phone-before-cast','picker-confirmed','receiver-touch','scenario-boundary','scenario-cleanup','ssdp-loopback-result','ad-samples'):
        metrics.append({'stage':stage,**pick(row,'verified phone_frames attempt channel user_actions_completed open_source_slots_before_test_cleanup remaining_fixture_slots canary_responses application_responses sampled_sends')})
    if stage=='scenario-off' and row.get('ok') is False:
        reason=str(row.get('detail') or '')
        classes=('target channel absent','fixture control unavailable','receiver did not decode','picker did not open','no two verified','no visible','Designated live row not visible','Cast affordance or source absent')
        code=next((tag for tag in classes if tag.casefold() in reason.casefold()),None)
        metrics.append({'stage':'scenario-off','ok':False,'reason_code':code,'error_class':row.get('error') if row.get('error') in ('RuntimeError','TimeoutError','TimeoutExpired','CalledProcessError','AssertionError','ValueError') else None})
stream_events=read('dlna-vpn-source.json',[])
counts={}
for event in stream_events:
    if not isinstance(event,dict):continue
    name=event.get('event')
    if name in ('description','soap','receiver-frame','slot-open','slot-close','request','stream-open','fixture-frame','reject'):
        key=(name,event.get('actor') if event.get('actor') in ('phone','receiver') else None,event.get('letter') if event.get('letter') in ('A','B') else None)
        counts[key]=counts.get(key,0)+1
counts=[dict(event=k[0],actor=k[1],letter=k[2],count=v) for k,v in counts.items()]
events_ok={k:v for k,v in verdict.items() if re.fullmatch('[A-Za-z0-9_ -]{1,90}',k) and type(v) is bool}
final={'build_run':46271280767,'artifact':15313949149,'version':'0.4.18-lab','version_code':1795900024,'android_api':35,
       'relay':pick(server,'loopback_only status bytes_served'),'guest_http':pick(http,'http_status bytes guest_receive_sha256'),
       'installation':pick(install,'fresh_install android_http_download android_pm_install_from_received_file archive_sha256 closed_file_sha256 installed_base_sha256'),
       'verdict':events_ok,'continuity_checkpoints':len(stamps),'same_install_observed':continuity,'observations':metrics,'cast_source_observations':counts}
(output/'receipt.json').write_text(json.dumps(final,indent=2)+'\n')
