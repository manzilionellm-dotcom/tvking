"""Test the installed release through the real UI and a controlled 1080p source."""
from installed_apk import installed_digest
import hashlib
import io
import json
import math
import os
import re
import statistics
import subprocess
import sys
import tempfile
import traceback
from xml.etree import ElementTree as ET
import threading
import time
from pathlib import Path

from PIL import Image

from audio_probe import AudioProbe
from native_capture import AndroidCapture, MissingCapture
from frame_motion import forward
from zap_identity import plans,network_observation
from process_exit import guest_exit
from labui import open_fixture_group,hit_visible,clear_playback_intros,choose,set_field,fields, enter, postpone_optimizer, permit_cellular
from screen_audit import snapshot,forensic_state
from catalog_view import caption
from labui import accessibility
from labui import safe_screen, PACKAGE, adb, isolate_app, launch, locate, press, tap, tree
from media_fixture import BASE, PORT, Fixture, witness, fixture_reference

now = time.monotonic
apk, out = map(Path, sys.argv[1:3])
dest = out / "media-trials.jsonl"


def emit(task, **values):
    with dest.open("a") as output:
        output.write(json.dumps({"task": task, "host_s": now(), **values})+"\n")


from emulator_display import EmulatorDisplay
display=EmulatorDisplay(emit)
ready_pid=None

from orientation import Viewport
viewport=Viewport()
def screenshot():
    return viewport.sample() if viewport.active else display.sample()

def size():
    try:return screenshot().size
    except MissingCapture:
        sizes=re.findall(r"(\d+)x(\d+)",adb("shell","wm","size",timeout=6))
        rotation=adb("shell","settings","get","system","user_rotation",timeout=4)
        if not sizes or rotation not in ("0","1","2","3"):raise
        w,h=map(int,sizes[-1]);return (h,w) if rotation in ("1","3") else (w,h)

def safe_observation(action,default=None):
    try:return action()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,ET.ParseError):return default

def swipe(direction, dims=None, duration=185):
    w, h = dims or size()
    y1, y2 = (.78,.24) if direction > 0 else (.24,.78)
    adb("shell", "input", "swipe", str(w//2), str(int(y1*h)), str(w//2), str(int(y2*h)), str(duration))


def scroll_find(regex, moves=6):
    for step in range(moves+1):
        try: return locate(regex,2.0)
        except TimeoutError:
            if step == moves: raise
            swipe(1)
            time.sleep(.15)


def reset():
    adb("shell","am","force-stop",PACKAGE)
    adb("shell","pm","clear",PACKAGE)
    isolate_app()
    subprocess.run(["adb","shell","pm","set-permission-flags",PACKAGE,
                    "android.permission.POST_NOTIFICATIONS","user-set","user-fixed"],capture_output=True)
    subprocess.run(["adb","shell","pm","grant",PACKAGE,"android.permission.POST_NOTIFICATIONS"],capture_output=True)
    launch()


def import_list(count):
    reset()
    if os.environ.get("SEVEN_SEED_VIDEO")=="1":
        from seeded_video import create_and_open
        try:return create_and_open(count,swipe,emit)
        except (TimeoutError,RuntimeError,ET.ParseError) as exc:
            emit("fixture-setup-retry",count=count,method="reopen-existing-fixture",failed_method="seeded-empty-database",reason=type(exc).__name__)
            for retry in range(2):
                adb("shell","am","force-stop",PACKAGE);launch()
                try:
                    row=open_fixture_group("LABGROUP000",r"LAB00000A")
                    emit("controlled-source",count=count,selectable=True,mode="previously seeded, reopened Android category")
                    return row
                except (TimeoutError,RuntimeError,ET.ParseError,subprocess.SubprocessError):pass
            reset()
    from normal_input import open_form,enter_actual,wait_result,find
    t=now()
    open_form('m3u')
    fields_verified=enter_actual('m3u',[f'{BASE}/catalog/{count}.m3u'])
    button=wait_result(lambda root:find(root,r'Load my channels|Charger mes cha'),18)
    if not accessibility(button,'click'):hit_visible(button)
    emit('fixture-form',field_confirmed=fields_verified)
    # Wait for the download before scrolling the home view, or a swipe can dismiss the dialog.
    deadline = t+180
    while not any(e['source']==f'catalog-{count}' and e['t']>=t for e in fixture.events):
        if now()>min(deadline,t+25): raise TimeoutError("no request for controlled catalog")
        time.sleep(.15)
    while now()<deadline:
        postpone_optimizer()
        try:
            group=scroll_find(r"LABGROUP000",1); break
        except TimeoutError: pass
    else: raise TimeoutError("imported group unavailable")
    tgroup=now(); first=open_fixture_group("LABGROUP000",r"LAB00000A"); selectable=now()
    req=next(e for e in fixture.events if e['source']==f'catalog-{count}' and e['t']>=t)
    emit("M3U", count=count, request_ms=round(1000*(req['t']-t)), server_write_ms=round(1000*(req['end']-req['t'])),
         timing_origin="before opening the source form",group_observed_ms=round(1000*(tgroup-t)), first_selectable_ms=None,
         request_to_selectable_ms=round(1000*(selectable-req['t'])),
         repository_commit_ms=None, result="channel-selectable")
    return first


def optical(expected, t, timeout=7, prior_marker=None):
    previous=None; previous_at=None; first=None; samples=0; wrong=0; unclassified=0; black=0; last_wrong_ms=None; seen=[]
    capture_missing=0;last_mark=None;last_capture_at=None;whole_black=0;old_start=None;longest_old=0
    def detail():
        return dict(observed_until_ms=round((now()-t)*1000),
                    last_composed_sample=list(last_mark) if last_mark else None,
                    last_composed_sample_ms=round((last_capture_at-t)*1000) if last_capture_at else None,
                    near_black_whole_screen_samples=whole_black,
                    longest_consecutive_pre_input_identical_counter_ms=round(longest_old*1000))
    while now()-t<timeout:
        try:
            image=screenshot();marker=witness(image)
        except MissingCapture:
            capture_missing+=1;previous=None;continue
        taken=now(); samples+=1
        last_mark=marker;last_capture_at=taken
        if prior_marker and marker==prior_marker:
            if old_start is None:old_start=taken
            longest_old=max(longest_old,taken-old_start)
        else:old_start=None
        if not marker:
            small=image.resize((32,32)).convert('RGB')
            if sum(max(rgb)<16 for rgb in small.getdata())>=.95*32*32:whole_black+=1
            unclassified+=1; previous=None
            w,h=image.size
            centre=image.crop((w*3//8,h*3//8,w*5//8,h*5//8)).resize((24,24))
            if sum(max(rgb[:3])<16 for rgb in centre.getdata())>=0.95*24*24:black+=1
            continue
        seen.append(marker[0])
        if marker[0] != expected:
            wrong+=1;last_wrong_ms=round(1000*(taken-t)); previous=None; continue
        if first is None: first=taken
        if previous is not None and previous_at is not None and forward(previous,marker,taken-previous_at):
            return dict(ok=True, **detail(),capture_missing=capture_missing,near_black_centre_samples=black,last_wrong_observation_ms=last_wrong_ms, first_correct_ms=round(1000*(first-t)), advancing_ms=round(1000*(taken-t)),
                        first_frame=previous[1],second_frame=marker[1],forward_frames=(marker[1]-previous[1])%256,frame_pair_observation_ms=round(1000*(taken-previous_at)),samples=samples,
                        wrong_samples=wrong,unclassified_samples=unclassified)
        previous=marker;previous_at=taken
    return dict(ok=False, **detail(),capture_missing=capture_missing,near_black_centre_samples=black,last_wrong_observation_ms=last_wrong_ms, first_correct_ms=round(1000*(first-t)) if first else None, advancing_ms=None,
                samples=samples,wrong_samples=wrong,unclassified_samples=unclassified,last_channel=seen[-1] if seen else None)


def player_received_a(since):
    received=any(e['t']>=since and not e['independent'] and e.get('source')=='A' and
                 e.get('resource')=='segment' and e['status']==200 for e in fixture.events)
    windows=safe_observation(forensic_state,{})
    focused=any((windows.get(k) or '').startswith(PACKAGE+'/') for k in ('window','activity'))
    return bool(received and focused and safe_observation(engine))


def open_first():
    from opening_dialogs import OpeningDialogs
    with OpeningDialogs(PACKAGE,emit) as dialogs:
        return _open_first(dialogs)

def _open_first(dialogs):
    global start_index,ready_pid
    target=import_list(2 if sys.argv[3] in ("zap","input-comparison") else 8)
    ready_pid=safe_observation(lambda:adb("shell","pidof",PACKAGE,timeout=4))
    match=re.search(r'\bLAB(\d{5})A\b',caption(target),re.I)
    if not match:raise RuntimeError("controlled channel identity absent from selected row")
    start_index=int(match[1])
    start=now(); hit_visible(target,dock=True)
    allowed=dialogs.wait(3.0)
    # An exposed point may still be intercepted by overlapping Flutter widgets.
    # Only retry when the exact source received no media request and the same row is still visible.
    if not any(not e['independent'] and e['source']=='A' and e['t']>=start for e in fixture.events):
        same=next((n for n in safe_observation(tree,ET.Element("hierarchy")).iter("node") if n.get("package")==PACKAGE and n.get("clickable")=="true" and
                   re.search(r"\bLAB%05dA\b"%start_index,caption(n),re.I)),None)
        if same is not None and accessibility(same,"click"):
            emit("opening-input-retry",method="same-channel-accessibility-click",first_touch_without_source_ms=round((now()-start)*1000))
            start=now();dialogs.wait(1)
    emit("cellular-dialog",shown=allowed)
    dialogs.foreground()
    obs=optical("A",start,42); emit("first-live",**obs,engine=safe_observation(engine),tone_at_output=safe_observation(lambda:sound.first("A",start)))
    if obs["ok"]:display.cross_check(witness)
    if not obs["ok"] and dialogs.foreground():
        resumed=now()
        obs=optical("A",resumed,30)
        emit('first-live-retry',method='acknowledged foreground cellular dialog',**obs)
    if not obs["ok"]:
        # Retry the same selection only if a fresh tree still contains that exact button.
        candidates=[n for n in safe_observation(tree,ET.Element("hierarchy")).iter("node") if n.get("package")==PACKAGE and n.get("clickable")=="true" and
                    re.search(r"\bLAB%05dA\b"%start_index,caption(n),re.I)]
        if candidates and accessibility(candidates[0],"click"):
            start=now(); dialogs.wait(3)
            obs=optical("A",start,20);emit("first-live-retry",method="same-channel-accessibility-click",**obs)
        if not obs["ok"]:
            result=display.recorder(witness)
            previous=None;moving=False
            for mark in result["markers"]:
                if mark is not None and mark[0]=="A" and previous is not None and previous[0]=="A" and mark[1]!=previous[1]:
                    moving=True;break
                previous=mark
            emit("first-live-recorded-display",moving=moving,**result)
            if not moving:
                consumed=[e for e in fixture.events if not e['independent'] and e.get('source')=='A' and e.get('resource')=='segment' and e['status']==200]
                # Preserve an unverified initial opening. Continue the UI trial only after
                # the fixture confirms that the process actually requested the selected A.
                observed_engine=safe_observation(engine)
                emit("initial-display-unverified",consumed_A=len(consumed),engine=observed_engine,process=state(),windows=safe_observation(forensic_state,{}))
                if sys.argv[3]=='zap' and os.environ.get('SEVEN_LAB_PAIR')=='1' and player_received_a(start):
                    emit("player-without-moving-display",verified_source_and_native_engine=True)
                    return
                if sys.argv[3] != "decoder-gap" or not consumed or not observed_engine:
                    raise RuntimeError("first channel has no verified moving picture")


def open_for_input():
    for attempt in range(1,4):
        if run_task("initial-video-input-"+str(attempt),open_first):return
        emit("input-setup-retry",attempt=attempt,remaining=3-attempt)
    raise RuntimeError("three initial video openings failed for input measurement")

def final_player_entry():
    root=tree()
    names={int(match[1]) for n in root.iter("node") if n.get("package")==PACKAGE for match in
           re.finditer(r"\bLAB(\d{5})[AB]\b",caption(n),re.I)}
    return next(iter(names)) if len(names)==1 else None

def settle(expected,duration=2.5):
    start=now();samples=[];missing=0
    while now()-start<duration or len(samples)+missing<2:
        try:mark=witness(screenshot())
        except MissingCapture:missing+=1;break
        samples.append({'t_ms':round((now()-start)*1000),'mark':mark})
        time.sleep(.12)
    markers=[v['mark'] for v in samples]
    passed=bool(not missing and len(markers)>=2 and all(m and m[0]==expected for m in markers)
                and any(forward(a['mark'],b['mark'],(b['t_ms']-a['t_ms'])/1000) for a,b in zip(samples,samples[1:])))
    return dict(ok=passed,window_ms=round((now()-start)*1000),samples=samples,capture_missing=missing)

from gesture_clock import align as align_android_clock,inject as inject_touch

def zap_trials():
    index=start_index
    for orientation in (os.environ["SEVEN_ZAP_ORIENTATION"],):
        dims=viewport.setup(orientation,adb,display,witness,emit)
        orientation_start=now()
        prepared=optical("A",orientation_start,20)
        emit("orientation-ready",orientation=orientation,logical=dims,verified=prepared.get("ok"),observation=prepared)
        if not prepared.get("ok") and not (os.environ.get('SEVEN_LAB_PAIR')=='1' and player_received_a(orientation_start)):
            raise RuntimeError("Orientation has no verified advancing initial programme; no gesture was injected")
        # The SDK console records the guest sound device independently of PulseAudio.
        # Keep the AV file private to the runner. Only tone counts and capture
        # properties enter the results artifact.
        clip=Path(os.environ["RUNNER_TEMP"])/"seven-one-zap-audio.webm"
        def capture_command(*args):
            return adb("emu","screenrecord",*args,timeout=15)
        capture_start=now()
        response=capture_command("start","--size","240x360","--fps","8","--time-limit","80",str(clip))
        capture_started=now()
        if "KO" in response:
            raise RuntimeError("Guest console AV capture unavailable")
        time.sleep(3)
        clock=align_android_clock(adb);emit("gesture-clock",orientation=orientation,alignment=clock)
        for batch,n in (("spaced",1),):
            rows=[]
            for i in range(n):
                # The only two rows are A=0 and B=1. All five intentional gestures alternate between them.
                pre=safe_observation(screenshot)
                premark=witness(pre) if pre is not None else None
                if pre is not None and pre.size!=dims:raise RuntimeError('Unexpected input-display geometry')
                if premark:index="AB".index(premark[0])
                tone_before=sound.since(now()-.65)
                moves=plans(batch,index);events=[]
                first=now();start_id=len(fixture.events)
                for step,(direction,next_index) in enumerate(moves):
                    w,h=dims;high,low=(.76,.28) if i%2==0 else (.86,.13)
                    a,b=(high,low) if direction==1 else (low,high)
                    coords=[round(w*.42),round(h*a),round(w*.42),round(h*b)]
                    try:
                        stamp,released,timing=inject_touch(adb,coords,165 if batch=="burst" else 240,clock)
                    except (OSError,subprocess.SubprocessError,ValueError) as exc:
                        event=dict(request=next_index,coordinates=coords,accepted=False,error=type(exc).__name__)
                        events.append(event);emit("gesture-injection-error",orientation=orientation,mode=batch,number=i+1,ordinal=step+1,**event)
                        break
                    event=dict(request=next_index,coordinates=coords,start_ms=round((stamp-first)*1000),release_ms=round((released-first)*1000),accepted=True,**timing)
                    events.append(event);emit("gesture-injected",orientation=orientation,mode=batch,number=i+1,ordinal=step+1,**event)
                    index=next_index
                    if batch=="burst" and step+1<len(moves):time.sleep(.10)
                if not events or not all(e.get("accepted") for e in events):
                    failure=dict(ok=False,orientation=orientation,screen=dims,gesture_fraction=round(high-low,2),mode=batch,number=i+1,
                        target="AB"[moves[-1][1]],target_entry=moves[-1][1],pre_gesture_letter=premark[0] if premark else None,
                        requests=events,error="android-input-injection",first_motion_verified=False,advancing_ms=None)
                    emit("zap",**failure);rows.append(failure);continue
                target="AB"[index]
                obs=optical(target,stamp,20,premark)
                optical_ok=obs['ok']
                stable=settle(target) if batch=="burst" else None
                overlay=safe_observation(final_player_entry) if batch=="burst" else None
                net=network_observation(fixture.events[start_id:],first,stamp,now(),index,released)
                obs.update(gesture_fraction=round(high-low,2),capture=viewport.status(),orientation=orientation,screen=dims,mode=batch,number=i+1,target=target,target_entry=index,
                           requests=events,unique_optical_programmes=2,first_motion_verified=optical_ok,settling=stable,pre_gesture_letter=premark[0] if premark else None,pre_gesture_counter=premark[1] if premark else None,
                           final_overlay_entry=overlay,**net,
                           pre_gesture_tone_windows_650ms=tone_before,post_last_tone_windows=sound.since(stamp),first_sound_ms=sound.first(target,stamp),audio_method="two successive 20 ms windows at the emulator output")
                exact_after_release=(overlay==index or net['latest_segment_entry']==index and net['exact_entry_confirmed_after_last'])
                obs['ok']=bool(premark and premark[0]!=target and optical_ok and (stable is None or stable['ok'] and exact_after_release) and (overlay is None or overlay==index))
                emit("zap",**obs); rows.append(obs)
                if batch=="spaced":time.sleep(.55)
            if len(rows)!=1 or rows[0].get('target')!='B' or not rows[0].get('first_motion_verified') or not prepared.get('ok'):
                raise RuntimeError('Expected two advancing images on initial A and then on the requested B')
            row=rows[0]
            time.sleep(6)
            captured_until=now()
            capture_command("stop")
            until=now()+6
            while now()<until and not clip.exists():
                time.sleep(.15)
            if not clip.exists():
                raise RuntimeError("Guest console did not produce a recording")
            from legacy_trials import inspect_audio
            read=inspect_audio(clip,0,captured_until-capture_start+1)
            streams=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_entries","stream=codec_type,codec_name,sample_rate,start_time","-of","json",str(clip)]))["streams"]
            emit("console-audio-witness",streams=streams,gesture_host_from_console_start_ms=round((stamp-capture_start)*1000),
                 console_start_ack_ms=round((capture_started-capture_start)*1000),recorded_audio=read)
            emit('single-action',orientation=orientation,gesture_count=1,A_frames=[prepared.get('first_frame'),prepared.get('second_frame')],
                 B_frames=[row.get('first_frame'),row.get('second_frame')],target=row['target'],first_correct_ms=row['first_correct_ms'],
                 moving_ms=row['advancing_ms'],B_tone_ms=row.get('first_sound_ms'),screen=dims)
    viewport.clear()
    safe_observation(lambda:adb('shell','wm','user-rotation','lock','0'))
    adb('emu','sensor','set','acceleration','0:9.78:0.81')
    adb("shell","settings","put","system","user_rotation","0")

def rec_control(pattern):
    try: return locate(pattern,1.5)
    except TimeoutError:
        w,h=size(); adb("shell","input","tap",str(w//2),str(h//2)); return locate(pattern,10)


def public_mp4():
    version=int(adb("shell","getprop","ro.build.version.sdk"))
    projection="_id:mime_type:_display_name:_size"
    if version>=29:projection+=":is_pending:relative_path"
    rows=adb("shell","content","query","--uri","content://media/external/video/media","--projection",projection)
    found=set()
    for line in rows.splitlines():
        vals=dict(re.findall(r"(\w+)=([^,]+)",line))
        if (vals.get("mime_type")=="video/mp4" and vals.get("_display_name","").startswith("7MOTION_")
            and int(vals.get("_size","0") or 0)>0 and vals.get("is_pending","0")=="0"
            and (version<29 or vals.get("relative_path","").strip("/")== "Movies/7 MOTION")):
            found.add(int(vals["_id"]))
    return found


def media_file(id_, expected_duration):
    uri=f"content://media/external/video/media/{id_}"
    local=source_dir/f"saved-{id_}.mp4"
    with local.open("wb") as f:
        subprocess.run(["adb","exec-out","content","read","--uri",uri],stdout=f,check=True,timeout=45)
    meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(local)]))
    audio=next((s for s in meta['streams'] if s.get('codec_type')=='audio'),{})
    video=next((s for s in meta['streams'] if s.get('codec_type')=='video'),{})
    secs=float(meta["format"]["duration"])
    markers=[]
    for sec in (.25,min(1.55,secs/2)):
        frame=subprocess.check_output(["ffmpeg","-nostdin","-v","error","-ss",str(sec),"-i",str(local),
                                     "-frames:v","1","-c:v","png","-f","image2pipe","pipe:1"],timeout=15)
        markers.append(witness(frame))
    with local.open("rb") as f: digest=hashlib.file_digest(f,"sha256").hexdigest()
    from recording_probe import checkpoints
    checked=checkpoints(local,secs) if sys.argv[3]=='rec' else []
    return dict(duration_s=secs,requested_s=expected_duration,av_checkpoints=checked,container=meta['format']['format_name'],
                video=video.get('codec_name'),audio=audio.get('codec_name'),markers=markers,sha256=digest,
                video_start_s=video.get('start_time'),audio_start_s=audio.get('start_time'))


def recordings():
    open_first()
    existing=public_mp4()
    created=[];saved={}
    for duration in (8,12,600):
        try:
            stop=r"(?im)^\s*(?:STOP|Arrêter|REC\s*·\s*(?:tap to stop|appuie pour arrêter))\s*$"
            tap(rec_control(r"(?im)^\s*REC\s*$")); time.sleep(.6)
            rec_control(stop)  # Confirmation that the UI entered the recording state.
            started=now()
            while now()-started<duration: time.sleep(min(1.,duration-(now()-started)) if now()-started<duration else 0)
            tap(rec_control(stop))
            deadline=now()+35; added=set()
            while now()<deadline and not added:
                added=public_mp4()-existing
                if not added: time.sleep(1)
            existing |= added
            evidence=[media_file(i,duration) for i in sorted(added)]
            emit("REC",requested_s=duration,public_items=len(added),files=evidence)
            created += list(added)
            saved.update({row:(meta['sha256'],duration) for row,meta in zip(sorted(added),evidence)})
        except Exception as exc:
            emit("REC",requested_s=duration,error=type(exc).__name__,ui=safe_observation(snapshot,[]),
                 command=exc.cmd[:3] if isinstance(exc,subprocess.TimeoutExpired) and isinstance(exc.cmd,list) and exc.cmd[:2]==["adb","exec-out"] else None,
                 exit_evidence=guest_exit(adb,PACKAGE,ready_pid))
            if duration<600:
                try:
                    button=locate(stop,1)
                    tap(button);time.sleep(1.4)
                    existing=public_mp4()
                except TimeoutError:pass
    adb("shell","am","force-stop",PACKAGE); launch()
    emit("REC-after-app-restart",total_created=len(created),present=sum(i in public_mp4() for i in created))
    if saved and sys.argv[3]=='rec':
        from recording_reopen import after_reboot
        after_reboot(saved,adb,public_mp4,media_file,optical,sound,emit)


def independent(stop, records):
    while not stop.is_set():
        t=now()
        try:
            data=subprocess.check_output(["ffmpeg","-nostdin","-v","error","-user_agent","Independent7Motion",
                                         "-i",BASE+"/A/live.m3u8","-frames:v","1","-threads","1",
                                         "-f","image2pipe","-c:v","png","pipe:1"],stderr=subprocess.DEVNULL,timeout=12)
            obs=witness(data)
        except (subprocess.SubprocessError,OSError): obs=None
        records.append({"t":now(),"elapsed":round(now()-t,3),"optical":obs})
        stop.wait(4)


def engine():
    # Read only the explicitly emitted engine label; logs can also hold private data.
    if not ready_pid or not ready_pid.isdecimal():return None
    log=adb("logcat","-d","-t","2000","--pid="+ready_pid,"-s","flutter:I","ExoPlayerImpl:I",timeout=6)
    candidates=re.findall(r'Moteur créé : (Media3|mpv)',log)
    return candidates[-1] if candidates else ("Media3 initialization in process logs" if "ExoPlayerImpl: Init" in log else None)


def state():
    try:
        query=subprocess.run(["adb","shell","pidof",PACKAGE],capture_output=True,text=True,timeout=4)
        pid=query.stdout.strip() if query.returncode in (0,1) else None
    except (OSError,subprocess.SubprocessError):pid=None
    codec=safe_observation(lambda:adb("shell","dumpsys","media.codec",timeout=5),"")
    return dict(process_alive=bool(pid) if pid is not None else None, codec_components=sorted(set(re.findall(r'\b(?:c2|OMX)\.[\w.\-]+',codec)))[:20])


def endurance():
    import datetime
    from soak_details import snapshot as extra
    probes=[]; stop=threading.Event()
    worker=threading.Thread(target=independent,args=(stop,probes),daemon=True); worker.start()
    try:
        for setup in (1,2,3):
            try:
                open_first();break
            except Exception as exc:
                evidence=guest_exit(adb,PACKAGE,ready_pid)
                emit("soak-open-failure",attempt=setup,error=type(exc).__name__,exit_evidence=evidence,
                     independent=probes[-1] if probes else None,ui=safe_observation(snapshot,[]),**state())
                if setup==3 or evidence.get('java') and evidence['java'].get('exception_classes'):raise
        start=prior=now(); capture_failures=0; first_missing=None; longest_capture_outage=0; emit("soak-start",utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),required_seconds=5400,first_channel="A",independent_probe_started=worker.is_alive()); last=None; outage=None; longest=0
        while now()-start<5400:
            try:frame=witness(screenshot())
            except MissingCapture:
                capture_failures+=1
                if first_missing is None:first_missing=now()
                emit("soak-capture-unavailable",elapsed_s=round(now()-start,2),count=capture_failures,
                     independent=probes[-1] if probes else None,**state())
                time.sleep(2.3);continue
            observed=now()
            if first_missing is not None:
                longest_capture_outage=max(longest_capture_outage,observed-first_missing)
                prior=observed;outage=None;first_missing=None
            if frame and frame[0]=="A" and frame!=last:
                if outage is not None:
                    emit("freeze-end",duration_s=round(observed-outage,2)); outage=None
                last=frame; prior=observed
            gap=observed-prior; longest=max(longest,gap)
            if gap>6 and outage is None:
                outage=prior
                events=[e for e in fixture.events if not e['independent'] and e["source"] in ("A","B")]
                process=state()
                emit("soak-forensics",**extra(adb,PACKAGE,fixture,sound,start,last),independent=probes[-1] if probes else None)
                emit("freeze-observed",t_since_start_s=round(observed-start,2),last_frame=last,
                     independent=probes[-1] if probes else None,
                     last_source_event={k:events[-1][k] for k in ("status","kind","source","t")} if events else None,
                     sound_last_2s_ms=sound.first("A",observed-2),**process)
                if process['process_alive'] is False:
                    emit("soak-aborted",completed=False,elapsed_s=round(observed-start,2),last_frame=last,
                         independent=probes[-1] if probes else None,exit_evidence=guest_exit(adb,PACKAGE,ready_pid))
                    raise RuntimeError("application process exited during the stable trial")
            emit("soak-sample",utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),elapsed_s=round(observed-start,2),optical=frame,gap_s=round(gap,2),
                 independent=probes[-1] if probes else None)
            time.sleep(2.3)
        emit("soak-summary",capture_loss_count=capture_failures,longest_capture_outage_s=round(max(longest_capture_outage,now()-first_missing if first_missing is not None else 0),2),duration_s=round(now()-start,2),longest_observed_gap_s=round(longest,2),
             independent_probes=len(probes),independent_frames=sum(bool(x['optical']) for x in probes))
        for seconds in (5,15,60):
            down=now();fixture.deny_until=down+seconds
            sample_index=len(fixture.events);during=[]
            while now()<fixture.deny_until:
                try:mark=witness(screenshot())
                except MissingCapture:mark=None
                during.append(dict(elapsed_s=round(now()-down,3),marker=mark,tone_A_1s_ms=sound.first("A",now()-1)))
                time.sleep(min(1.2,max(0,fixture.deny_until-now())))
            t=fixture.deny_until
            obs=optical("A",t,45)
            emit("server-cut",seconds=seconds,**obs)
            denied=[e for e in fixture.events[sample_index:] if not e.get("independent") and e["status"]==503 and e.get("source") in ("A","B")]
            emit("cut-trace",requested_seconds=seconds,server_deny_start_host_s=down,server_restore_host_s=t,during=during,
                denied_phone_requests=len(denied),independent=probes[-1] if probes else None,post_restore=extra(adb,PACKAGE,fixture,sound,start,last))
    finally:
        stop.set(); worker.join(timeout=14)


def player_cycles():
    first=import_list(8)
    for cycle in range(31):
        if cycle:
            first=locate("LAB00000A",12)
        t=now();tap(first)
        obs=optical("A",t,18)
        if not obs["ok"]:
            emit("cycle-failed",cycle=cycle,**obs)
            return
        adb("shell","input","keyevent","KEYCODE_BACK")
        locate("LAB00000A",12)
        time.sleep(4)
        if cycle in (0, 10, 20, 30):
            memory=adb("shell","dumpsys","meminfo",PACKAGE)
            total=re.search(r'TOTAL PSS:\s*(\d+)',memory)
            emit("player-closed",cycle=cycle,idle_seconds=4,pss_kib=int(total[1]) if total else None,
                 source_requests_last_3s=sum(e['t']>now()-3 and not e['independent'] and e['source'] in ('A','B') for e in fixture.events),
                 **state())
    t=now();tap(locate("LAB00000A",10))
    if not optical("A",t,18)["ok"]: return
    trim=adb("shell","am","send-trim-memory",PACKAGE,"RUNNING_CRITICAL")
    emit("memory-trim",system_command_accepted="Error" not in trim,**optical("A",now(),20))


def run_task(name,fn):
    try:
        fn()
    except Exception as exc:
        stack=[dict(file=Path(frame.filename).name,line=frame.lineno,fn=frame.name) for frame in traceback.extract_tb(exc.__traceback__)[-8:]]
        cmd=getattr(exc,"cmd",[])
        # Keep only binary/ADB operation, never sampled URLs, credentials or application log text.
        command=" ".join(cmd[:3]) if isinstance(cmd,list) and cmd and cmd[0]=="adb" and len(cmd)>2 and cmd[2] in ("screencap","screenrecord","am","dumpsys","input","pidof","pm","settings","cat") else (str(cmd[0]) if isinstance(cmd,list) and cmd and cmd[0] in ("adb","ffprobe","ffmpeg") else None)
        emit("failure",stage=name,error=type(exc).__name__,stack=stack,command=command,timeout_s=getattr(exc,"timeout",None),
             ui=safe_observation(snapshot,[]),windows=safe_observation(forensic_state,{}),process=state(),exit_evidence=guest_exit(adb,PACKAGE,ready_pid),
             reason=str(exc) if type(exc) in (TimeoutError,RuntimeError) and "http" not in str(exc) else None)
        return False
    return True


with tempfile.TemporaryDirectory() as tmp:
    source_dir=Path(tmp)
    # Ce banc API 25 a déjà installé le candidat exact dans device.sh.
    # Le contrôle de contenu immédiatement ci-dessous reste obligatoire.
    if not (sys.argv[3] == "decoder-gap" and os.environ.get("SEVEN_API") == "25"):
        adb("install", "-r", str(apk), timeout=180)
    isolate_app()

    with apk.open("rb") as f: expected=hashlib.file_digest(f,"sha256").hexdigest()
    installed_sha=installed_digest(PACKAGE,expected,apk.stat().st_size)
    if installed_sha != expected: raise RuntimeError("Installed APK file hash mismatch")
    emit("apk",sha256=installed_sha,source="self-authored numbered 16 fps fixture; A=440 Hz, B=880 Hz",
         optical_clock="host ADB command to receipt of second distinct on-screen counter; upper bound")
    adb("reverse",f"tcp:{PORT}",f"tcp:{PORT}")
    fixture_factory=Fixture
    if sys.argv[3]=="rec":
        from recording_probe import fixture as fixture_factory
    from legacy_sound import LegacySound as AndroidSound
    with fixture_factory(source_dir) as fixture, AndroidSound() as sound:
        emit("digital-audio-witness",**sound.status())
        fixture.tag_playback=sys.argv[3]=='zap' and os.environ.get('SEVEN_LAB_PAIR')=='1'
        if os.environ.get('SEVEN_LAB_PAIR')=='1':
            fixture.legacy_mode='continuous'
            emit('paired-source',mode=fixture.legacy_mode,tagged_sessions=fixture.tag_playback)
        emit("fixture-reference",programmes=fixture_reference(source_dir),hls_segment_seconds=1)
        if sys.argv[3]=="decoder-gap":
            from legacy_trials import run
            if not run_task("decoder-gap",lambda:run(open_for_input,screenshot,fixture,sound,emit)):sys.exit(1)
            sys.exit(0)
        if sys.argv[3]=="input-comparison":
            from input_compare import run
            if not run_task("input-comparison",lambda:run(open_for_input,screenshot,optical,emit,fixture,sound)):sys.exit(1)
            sys.exit(0)
        if sys.argv[3]=="lifecycle":
            import lifecycle_device
            if not run_task("android-lifecycle",lambda:lifecycle_device.run(open_first,optical,emit,sound)):sys.exit(1)
            sys.exit(0)
        if sys.argv[3]=="rec":
            if not run_task("recordings",recordings): sys.exit(1)
            sys.exit(0)
        if sys.argv[3]=="cycles":
            if not run_task("player-cycles",player_cycles): sys.exit(1)
            sys.exit(0)
        if sys.argv[3]=="smoke":
            if not run_task("phone-play",open_first): sys.exit(1)
            d=size(); start=now(); swipe(1,d)
            result=optical("B",start,15); emit("one-zap",**result,engine=engine(),sound_ms=sound.first("B",start))
            if not result["ok"]: raise SystemExit(1)
            sys.exit(0)
        if len(sys.argv)>3 and sys.argv[3]=="scroll":
            import scroll_perfetto as scroll
            def shelves():
                import_list(6000)
                results=[]
                results.append(run_task("scroll-chains",lambda:scroll.measure("chains",emit,fixture,out)))
                def to_home():
                    root=safe_observation(tree,ET.Element("hierarchy"))
                    header=next((n for n in root.iter("node") if n.get("package")==PACKAGE and
                                re.fullmatch(r"LABGROUP\d{3}(?:\s+\d+)?",caption(n),re.I) and n.get("clickable")=="true"),None)
                    if header is not None:
                        if not accessibility(header,"click"):hit_visible(header)
                    else:
                        adb("shell","input","keyevent","KEYCODE_BACK")
                    time.sleep(.7)
                    if not safe_observation(lambda:any(n.get("package")==PACKAGE for n in tree().iter("node")),False):launch()
                to_home()
                results.append(run_task("scroll-categories",lambda:scroll.measure("categories",emit,fixture,out)))
                def movie_page():
                    for _ in range(12):
                        try:
                            movies=locate(r"^(Movies|Films|Cin.ma)$",1);break
                        except TimeoutError:swipe(-1)
                    else:raise TimeoutError("Movies shelf unavailable")
                    if not accessibility(movies,"click"):hit_visible(movies)
                    locate(r"Lab Film",20)
                movie_page()
                results.append(run_task("scroll-movie-posters",lambda:scroll.measure("movie-posters",emit,fixture,out)))
                emit("scroll-shelves",valid=results)
                node=scroll_find("Lab Film",4)
                before=now();tap(node)
                try:
                    play=locate(r"^(Play|Watch|Lire)( now| maintenant)?$",2);tap(play)
                except TimeoutError: pass
                for target in "AB":
                    trial=optical(target,before,10)
                    if trial["ok"]:
                        emit("cinema",**trial);break
                else: emit("cinema",ok=False)
                if not all(results):raise RuntimeError("one or more scrolling shelves incomplete")
            if not run_task("scroll-and-cinema",shelves): sys.exit(1)
            sys.exit(0)
        if sys.argv[3]=="zap":
            if not run_task("open-small-playlist",open_for_input): sys.exit(1)
            if not run_task("zaps",zap_trials): sys.exit(1)
            sys.exit(0)
        if sys.argv[3]=="soak":
            if not run_task("stable-and-cuts",endurance): sys.exit(1)
            sys.exit(0)
        outcomes=[]
        for n in (5000,20000):
            def measure_catalog():
                import_list(n)
                adb("shell","am","force-stop",PACKAGE); start=now(); launch()
                node=scroll_find("LABGROUP000"); tap(node); locate("LAB00000A")
                emit("catalog-reopen",count=n,selectable_ms=round(1000*(now()-start)))
            outcomes.append(run_task(f"M3U-{n}",measure_catalog))
        outcomes.append(run_task("recordings",recordings))
        outcomes.append(run_task("player-cycles",player_cycles))
        if not all(outcomes): sys.exit(1)
