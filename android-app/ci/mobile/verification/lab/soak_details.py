"""Record dated, redacted Android display/decoder/process evidence from the fixture only."""
import datetime,re,subprocess,time
def snapshot(adb,package,fixture,sound,started,last_frame):
    now=time.monotonic()
    def call(*args):
        try:return adb(*args,timeout=5)
        except (OSError,subprocess.SubprocessError,RuntimeError):return ''
    pid=call('shell','pidof',package).strip()
    pid=pid if pid.isdecimal() else None
    codec=call('shell','dumpsys','media.codec')
    log=call('logcat','-d','-t','1100','--pid='+pid,'-s','MediaCodec:I','CCodec:I','ACodec:I','ExoPlayerImpl:I','AudioTrack:I')if pid else ''
    # No raw app logs, URIs, SSIDs or device codes are retained.
    codec_names=sorted(set(re.findall(r'\b(?:c2|OMX)\.[A-Za-z0-9_.-]+',codec+'\n'+log)))[:45]
    exo=sorted(set(re.findall(r'ExoPlayerImpl:\s*(Init|Release)\b',log)))
    media=[e for e in fixture.events if not e.get('independent') and e.get('source') in ('A','B') and now-15<=e['t']<=now]
    endpoint=[e for e in media if e.get('resource')=='segment']
    return dict(utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),host_s=now,elapsed_s=round(now-started,3),pid=pid,
        last_advancing_frame=last_frame,codec_components=codec_names,media3_log_events=exo,
        last_server_status=media[-1]['status'] if media else None,last_http_media=media[-1]['source'] if media else None,
        last_consumed_segment={'channel':endpoint[-1]['source'],'sequence':endpoint[-1].get('sequence')} if endpoint else None,last_response_age_ms=round((now-media[-1]['end'])*1000) if media else None,
        upstream_requests_15s=len(media),source_http_503_15s=sum(e['status']==503 for e in media),
        sound_A_2s_ms=sound.first('A',now-2),sound_B_2s_ms=sound.first('B',now-2))
