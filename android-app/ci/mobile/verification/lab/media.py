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


from first_live_planes import TrialFrames, focus, visible_state, more_events
from decoder_gap import calibrate_source, clocks, native_events, surfaces
display=AndroidCapture(emit)
trial_frames=None
ready_pid=None

def screenshot():
    return display.sample()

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
            emit("fixture-setup-retry",count=count,method="normal-source-form",failed_method="seeded-empty-database",reason=type(exc).__name__)
            reset()
    from extended_ui import source_form
    t=now()
    source_form(r"Add an M3U list|Ajouter une liste M3U",[f"{BASE}/catalog/{count}.m3u"])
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


def optical(expected, t, timeout=7):
    previous=None; first=None; samples=0; wrong=0; unclassified=0; black=0; last_wrong_ms=None; seen=[]
    capture_missing=0
    while now()-t<timeout:
        try:
            image=screenshot();marker=witness(image)
            if trial_frames is not None:
                trial_frames.keep("adb",image)
        except MissingCapture:
            capture_missing+=1;previous=None;continue
        taken=now(); samples+=1
        if not marker:
            unclassified+=1; previous=None
            w,h=image.size
            centre=image.crop((w*3//8,h*3//8,w*5//8,h*5//8)).resize((24,24))
            if sum(max(rgb[:3])<16 for rgb in centre.getdata())>=0.95*24*24:black+=1
            continue
        seen.append(marker[0])
        if marker[0] != expected:
            wrong+=1;last_wrong_ms=round(1000*(taken-t)); previous=None; continue
        if first is None: first=taken
        if previous is not None and marker[1]!=previous[1]:
            return dict(ok=True, capture_missing=capture_missing,near_black_centre_samples=black,last_wrong_observation_ms=last_wrong_ms, first_correct_ms=round(1000*(first-t)), advancing_ms=round(1000*(taken-t)),
                        first_frame=previous[1],second_frame=marker[1],samples=samples,
                        wrong_samples=wrong,unclassified_samples=unclassified)
        previous=marker
    return dict(ok=False, capture_missing=capture_missing,near_black_centre_samples=black,last_wrong_observation_ms=last_wrong_ms, first_correct_ms=round(1000*(first-t)) if first else None, advancing_ms=None,
                samples=samples,wrong_samples=wrong,unclassified_samples=unclassified,last_channel=seen[-1] if seen else None)


def open_first():
    global start_index,ready_pid
    target=import_list(2 if sys.argv[3]=="zap" else 8)
    ready_pid=safe_observation(lambda:adb("shell","pidof",PACKAGE,timeout=4))
    match=re.search(r'\bLAB(\d{5})A\b',caption(target),re.I)
    if not match:raise RuntimeError("controlled channel identity absent from selected row")
    start_index=int(match[1])
    start=now(); hit_visible(target,dock=True)
    allowed=clear_playback_intros(3.0)
    # An exposed point may still be intercepted by overlapping Flutter widgets.
    # Only retry when the exact source received no media request and the same row is still visible.
    if not any(not e['independent'] and e['source']=='A' and e['t']>=start for e in fixture.events):
        same=next((n for n in safe_observation(tree,ET.Element("hierarchy")).iter("node") if n.get("package")==PACKAGE and n.get("clickable")=="true" and
                   re.search(r"\bLAB%05dA\b"%start_index,caption(n),re.I)),None)
        if same is not None and accessibility(same,"click"):
            emit("opening-input-retry",method="same-channel-accessibility-click",first_touch_without_source_ms=round((now()-start)*1000))
            start=now();clear_playback_intros(1)
    emit("cellular-dialog",shown=allowed)
    obs=optical("A",start,42); emit("first-live",**obs,engine=safe_observation(engine),tone_at_output=safe_observation(lambda:sound.first("A",start)))
    if not obs["ok"]:
        # Retry the same selection only if a fresh tree still contains that exact button.
        candidates=[n for n in safe_observation(tree,ET.Element("hierarchy")).iter("node") if n.get("package")==PACKAGE and n.get("clickable")=="true" and
                    re.search(r"\bLAB%05dA\b"%start_index,caption(n),re.I)]
        if candidates and accessibility(candidates[0],"click"):
            start=now(); clear_playback_intros(3)
            obs=optical("A",start,20);emit("first-live-retry",method="same-channel-accessibility-click",**obs)
        if not obs["ok"]:
            result=display.recorder(witness)
            previous=None;moving=False
            for mark in result["markers"]:
                if mark is not None and mark[0]=="A" and previous is not None and previous[0]=="A" and mark[1]!=previous[1]:
                    moving=True;break
                previous=mark
            emit("first-live-recorded-display",moving=moving,**result)
            if not moving:raise RuntimeError("first channel has no verified moving picture")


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
                and len({m[1] for m in markers if m})>=2)
    return dict(ok=passed,window_ms=round((now()-start)*1000),samples=samples,capture_missing=missing)

def zap_trials():
    index=start_index
    for orientation in ("portrait","landscape"):
        adb("shell","settings","put","system","accelerometer_rotation","0")
        adb("shell","settings","put","system","user_rotation","0" if orientation=="portrait" else "1")
        time.sleep(1)
        dims=size()
        for batch,n in (("spaced",50),("burst",5)):
            rows=[]
            for i in range(n):
                # The only two rows are A=0 and B=1. All five intentional gestures alternate between them.
                moves=plans(batch,index);events=[]
                first=now();start_id=len(fixture.events)
                for step,(direction,next_index) in enumerate(moves):
                    stamp=now();swipe(direction,dims,125 if batch=="burst" else 185);released=now()
                    events.append(dict(request=next_index,start_ms=round((stamp-first)*1000),release_ms=round((released-first)*1000)))
                    index=next_index
                    if batch=="burst" and step+1<len(moves):time.sleep(.10)
                target="AB"[index]
                obs=optical(target,stamp,7)
                optical_ok=obs['ok']
                stable=settle(target) if batch=="burst" else None
                overlay=safe_observation(final_player_entry) if batch=="burst" else None
                net=network_observation(fixture.events[start_id:],first,stamp,now(),index,released)
                obs.update(orientation=orientation,screen=dims,mode=batch,number=i+1,target=target,target_entry=index,
                           requests=events,unique_optical_programmes=2,first_motion_verified=optical_ok,settling=stable,
                           final_overlay_entry=overlay,**net,
                           first_sound_ms=sound.first(target,stamp),audio_method="two successive 20 ms windows at the emulator output")
                obs['ok']=bool(optical_ok and (stable is None or stable['ok']) and (overlay is None or overlay==index))
                emit("zap",**obs); rows.append(obs)
                if batch=="spaced":time.sleep(.55)
            vals=sorted(x["advancing_ms"] for x in rows if x["ok"])
            emit("zap-summary",orientation=orientation,screen=dims,mode=batch,success=len(vals),total=n,
                 p50_ms=statistics.median(vals) if vals else None,p95_ms=vals[math.ceil(.95*len(vals))-1] if vals else None,
                 worst_ms=max(vals,default=None))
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
        start=prior=now(); capture_failures=0; first_missing=None; longest_capture_outage=0; emit("soak-start",required_seconds=5400,first_channel="A",independent_probe_started=worker.is_alive()); last=None; outage=None; longest=0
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
                emit("freeze-observed",t_since_start_s=round(observed-start,2),last_frame=last,
                     independent=probes[-1] if probes else None,
                     last_source_event={k:events[-1][k] for k in ("status","kind","source","t")} if events else None,
                     sound_last_2s_ms=sound.first("A",observed-2),**process)
                if process['process_alive'] is False:
                    emit("soak-aborted",completed=False,elapsed_s=round(observed-start,2),last_frame=last,
                         independent=probes[-1] if probes else None,exit_evidence=guest_exit(adb,PACKAGE,ready_pid))
                    raise RuntimeError("application process exited during the stable trial")
            emit("soak-sample",elapsed_s=round(observed-start,2),optical=frame,gap_s=round(gap,2),
                 independent=probes[-1] if probes else None)
            time.sleep(2.3)
        emit("soak-summary",capture_loss_count=capture_failures,longest_capture_outage_s=round(max(longest_capture_outage,now()-first_missing if first_missing is not None else 0),2),duration_s=round(now()-start,2),longest_observed_gap_s=round(longest,2),
             independent_probes=len(probes),independent_frames=sum(bool(x['optical']) for x in probes))
        for seconds in (5,15,60):
            fixture.deny_until=now()+seconds
            time.sleep(seconds); t=now()
            obs=optical("A",t,45)
            emit("server-cut",seconds=seconds,**obs)
    finally:
        stop.set(); worker.join(timeout=14)


def player_cycles():
    global ready_pid
    from catalog_view import bounds
    def entry():
        failure=None
        for trial in (1,2,3):
            try:
                target=import_list(8)
                return target
            except (TimeoutError,RuntimeError,ET.ParseError) as e:
                emit('cycle-catalogue-setup',attempt=trial,error=type(e).__name__)
                failure=e
        raise failure
    def row_visible(root):
        from catalog_view import channel_visible
        return channel_visible(root,PACKAGE,r"LAB%05dA"%start_index,r"LABGROUP000")

    def visible_row():
        root = safe_observation(tree, ET.Element("hierarchy"))
        return row_visible(root)

    def wait_return(seconds):
        deadline = now() + seconds
        while now() < deadline:
            target = visible_row()
            if target is not None:
                return target
            time.sleep(.2)
        return None

    def overlay_back():
        # Le lecteur affiche un bouton retour sans libellé juste à gauche
        # du titre. Les limites des deux contrôles proviennent du même arbre.
        root = safe_observation(tree, ET.Element("hierarchy"))
        candidates = [n for n in root.iter("node") if n.get("package") == PACKAGE]
        titles = [n for n in candidates if re.fullmatch(
            r"LAB%05dA" % start_index, caption(n), re.I)]
        for title in titles:
            tx, ty, tr, tb = bounds(title)
            if tx <= 12:
                continue
            for node in candidates:
                left, top, right, bottom = bounds(node)
                if (node.get("clickable") == "true" and node.get("enabled") == "true"
                        and left < right <= tx + 6 and bottom > top
                        and top <= (ty + tb) / 2 <= bottom and tx - right < 60):
                    return node
        return None

    def close_player(cycle):
        # Le premier retour Android et les contrôles de repli sont rapportés
        # séparément. Ne jamais balayer le lecteur pour chercher une catégorie.
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        target = wait_return(7)
        if target is not None:
            return target, "android-back"
        if safe_observation(final_player_entry) != start_index:
            raise RuntimeError("Ni liste ni chaîne d'origine après le retour Android")
        emit("cycle-back-still-in-player", cycle=cycle)
        button = overlay_back()
        if button is None:
            w, h = size()
            adb("shell", "input", "tap", str(w//2), str(h//2))
            button = overlay_back()
        if button is not None:
            if not accessibility(button, "click"):
                tap(button)
            target = wait_return(8)
            if target is not None:
                return target, "player-back-arrow"
        if safe_observation(final_player_entry) == start_index:
            # Le même écran gère mediaStop via Navigator.maybePop. La mesure
            # de repos démarre uniquement après réception de la vraie liste.
            adb("shell", "input", "keyevent", "KEYCODE_MEDIA_STOP")
            target = wait_return(12)
            if target is not None:
                return target, "player-media-stop"
        raise RuntimeError("Retour à la liste non confirmé après les contrôles du lecteur")

    def instances():
        logs=safe_observation(lambda:adb('logcat','-d','-v','brief','--pid='+ready_pid,'ExoPlayerImpl:I','*:S',timeout=12),'')
        return set(re.findall(r'\bInit\s+([a-fA-F0-9]+)',logs))
    def measurement(cycle,stage,tready,since):
        mem=adb('shell','dumpsys','meminfo',PACKAGE,timeout=20)
        total=re.search(r'TOTAL PSS:\s*(\d+)',mem) or re.search(r'^\s*TOTAL\s+(\d+)',mem,re.M)
        proc=adb('shell','pidof',PACKAGE).strip()
        lg=safe_observation(lambda:adb('logcat','-d','-v','brief','--pid='+proc,'ExoPlayerImpl:I','*:S',timeout=10),'')
        init=set(re.findall(r'\bInit\s+([a-fA-F0-9]+)',lg))
        closed=set(re.findall(r'\bRelease\s+([a-fA-F0-9]+)',lg))
        uid=adb('shell','stat','-c','%u','/data/user/0/'+PACKAGE)
        established=None
        try:
            tables=[adb('shell','cat','/proc/net/'+f) for f in ('tcp','tcp6')]
            established=sum(len(cols)>7 and cols[3]=='01' and cols[7]==uid and cols[2].endswith(':%04X'%PORT)
                            for tab in tables for line in tab.splitlines()[1:] for cols in [line.split()])
        except (OSError,subprocess.SubprocessError):pass
        emit('player-memory',cycle=cycle,stage=stage,idle_to_measurement_s=round(tready-since,3),
             pss_kib=int(total[1]) if total else None,requested_media_after_idle=sum(e['t']>=since+2 and e['t']<=tready and not e['independent'] and e['source'] in ('A','B') for e in fixture.events),
             userspace_engine_ids_in_retained_log=len(init),userspace_engine_releases_in_retained_log=len(closed),
             unmatched_engine_ids_in_retained_log=len(init-closed) if init else None,
             established_source_sockets_for_app=established,**state())
    target=entry()
    global start_index
    start_index=int(re.search(r"\bLAB(\d{5})A\b",caption(target),re.I)[1])
    ready_pid=adb('shell','pidof',PACKAGE).strip()
    def opened(t):
        return [e for e in fixture.events if e['t']>=t and not e['independent'] and e.get('source')=='A' and e.get('kind')=='playlist']
    from diagnostic_source import android_layers,display_console
    global trial_frames
    calibration=calibrate_source(fixture.root)
    emit("dim-reference",levels=.12,calibration=calibration)
    if not all(r['matched'] for r in calibration): raise RuntimeError('Source gain calibration failed')
    missed_open=False
    for attempt in range(1,6):
        if attempt>1:
            # Start on the same persisted catalogue after a clean process restart.
            # The fixture contains only our eight synthetic rows.
            adb('shell','am','force-stop',PACKAGE)
            launch()
            target=entry()
            start_index=int(re.search(r"\bLAB(\d{5})A\b",caption(target),re.I)[1])
            ready_pid=adb('shell','pidof',PACKAGE).strip()
        source_records=[];console_records=[];stop=threading.Event()
        trial_frames=TrialFrames()
        diag_clock=clocks()
        initial_focus=focus()
        def console_marker(image):
            trial_frames.keep('console',image)
            return witness(image)
        source_probe=threading.Thread(target=independent,args=(stop,source_records),daemon=True)
        console_probe=threading.Thread(target=display_console,args=(stop,console_records,console_marker),daemon=True)
        source_probe.start(); console_probe.start()
        start=now()
        try:
            semantic=accessibility(target,"click")
            if not semantic:hit_visible(target,dock=True)
            gesture_done=now()
            intros=clear_playback_intros(2)
            intros_done=now()
            observation=optical("A",start,45)
            end=now()
            stop.set()
            final_focus=focus()
            final_ui=visible_state()
            source_probe.join(14);console_probe.join(10)
            native=safe_observation(lambda:native_events(ready_pid,diag_clock,start,end),[])
            extra=more_events(ready_pid,diag_clock,start,end)
            surface=safe_observation(lambda:surfaces(diag_clock,start,end),[])
            retained=trial_frames.diagnose(out,attempt,start)
            emit("diagnostic-ouverture",attempt=attempt,expected_entry=start_index,gesture="semantic" if semantic else "coordinate",
                 gesture_done_ms=round((gesture_done-start)*1000),intros=intros,intros_done_ms=round((intros_done-start)*1000),
                 observation_end_ms=round((end-start)*1000),clock=diag_clock,initial_focus=initial_focus,
                 final_focus=final_focus,final_ui=final_ui,native=native,extra=extra,surfaces=surface,planes=retained,
                 requests=[dict(ms=round((e['t']-start)*1000),source=e['source'],kind=e['kind'],entry=e.get('lab_entry'),status=e.get('status')) for e in fixture.events if start<=e['t']<=end and not e['independent'] and e['source'] in ('A','B')])
            trial_frames=None
            app_requests=[e for e in fixture.events if e.get("t",0)>=start and not e.get("independent") and e.get("source")=="A"]
            events=[e for e in fixture.events if e.get("t",0)>=start and e.get("independent") and e.get("source")=="A"]
            good=lambda ev:sum(200<=int(e.get("status") or 0)<300 for e in ev)
            emit("lecture-double-capture",attempt=attempt,optical=observation,console=console_records,source_frames=source_records,
                 source_media_segments=sum(e.get("kind")!="playlist" for e in app_requests),source_http_ok=good(app_requests),
                 independent_http_ok=good(events),edges=android_layers(PACKAGE),same_pid=adb("shell","pidof",PACKAGE).strip()==ready_pid)
            missed_open |= not observation['ok']
        finally:
            stop.set()
        if attempt >= 3 and missed_open:
            break
    rows=[json.loads(l) for l in dest.read_text().splitlines()]
    attempts=[r for r in rows if r["task"]=="lecture-double-capture"]
    emit("bilan-lecture-45s",attempted=len(attempts),advancing=sum(r["optical"]["ok"] for r in attempts))
    if not 3 <= len(attempts) <= 5 or any(not r["optical"]["ok"] for r in attempts):
        raise RuntimeError("Un des trois premiers Direct manque de mouvement sur le compositeur Android")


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
    adb("install","-r",str(apk),timeout=120); isolate_app()

    installed_sha=installed_digest(PACKAGE)
    with apk.open("rb") as f: expected=hashlib.file_digest(f,"sha256").hexdigest()
    if installed_sha != expected: raise RuntimeError("Installed APK file hash mismatch")
    emit("apk",sha256=installed_sha,source="self-authored 1080p16 HLS, A=440 Hz, B=880 Hz",
         optical_clock="host ADB command to receipt of second distinct on-screen counter; upper bound")
    adb("reverse",f"tcp:{PORT}",f"tcp:{PORT}")
    fixture_factory=Fixture
    if sys.argv[3]=="rec":
        from recording_probe import fixture as fixture_factory
    with fixture_factory(source_dir) as fixture, AudioProbe() as sound:
        fixture.tag_playback=(sys.argv[3]=="zap")
        emit("fixture-reference",programmes=fixture_reference(source_dir),hls_segment_seconds=1)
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
            if os.environ.get("SEVEN_FRAME_PROBE")=="1":
                import_list(6000)
                scroll.measure("chains",emit,fixture,out)
                sys.exit(0)
            def shelves():
                import_list(6000)
                results=[]
                results.append(run_task("scroll-chains",lambda:scroll.measure("chains",emit,fixture,out)))
                def to_home():
                    def at_home():
                        r=safe_observation(tree,ET.Element("hierarchy"))
                        labels=[caption(n) for n in r.iter("node") if n.get("package")==PACKAGE]
                        return any(re.search(r'From your channels|World Radio|Vos cha.nes|Depuis vos cha.nes',v,re.I) for v in labels)
                    if at_home():return
                    root=safe_observation(tree,ET.Element("hierarchy"))
                    nav=next((n for n in root.iter("node") if n.get("package")==PACKAGE and
                              re.fullmatch(r'Home|Accueil',caption(n),re.I) and n.get("clickable")=="true"),None)
                    if nav is not None:
                        if not accessibility(nav,"click"):hit_visible(nav)
                        limit=now()+4
                        while now()<limit:
                            if at_home():return
                            time.sleep(.18)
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
            if not run_task("open-small-playlist",open_first): sys.exit(1)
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

