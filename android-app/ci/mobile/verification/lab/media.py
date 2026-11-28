"""Test the installed release through the real UI and a controlled 1080p source."""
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
import threading
import time
from pathlib import Path

from PIL import Image

from audio_probe import AudioProbe
from labui import open_fixture_group,hit_visible,clear_playback_intros,choose,set_field,fields, enter, postpone_optimizer, permit_cellular
from screen_audit import snapshot,forensic_state
from catalog_view import caption
from labui import accessibility
from labui import safe_screen, PACKAGE, adb, isolate_app, launch, locate, press, tap, tree
from media_fixture import BASE, PORT, Fixture, witness

now = time.monotonic
apk, out = map(Path, sys.argv[1:3])
dest = out / "media-trials.jsonl"


def emit(task, **values):
    with dest.open("a") as output:
        output.write(json.dumps({"task": task, "host_s": now(), **values})+"\n")


def screenshot():
    return subprocess.check_output(["adb","exec-out","screencap","-p"], timeout=10)


def size():
    return Image.open(io.BytesIO(screenshot())).size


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
        return create_and_open(count,swipe,emit)
    choose(r"Add an M3U list|Ajouter une liste M3U",50)
    set_field(fields()[0],f"{BASE}/catalog/{count}.m3u")
    button = scroll_find(r"Load my channels|Charger mes cha", 3)
    t = now(); choose(r"Load my channels|Charger mes cha",5)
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
         group_observed_ms=round(1000*(tgroup-t)), first_selectable_ms=round(1000*(selectable-t)),
         repository_commit_ms=None, result="channel-selectable")
    return first


def optical(expected, t, timeout=7):
    previous=None; first=None; samples=0; wrong=0; unclassified=0; seen=[]
    while now()-t<timeout:
        marker=witness(screenshot()); taken=now(); samples+=1
        if not marker:
            unclassified+=1; previous=None; continue
        seen.append(marker[0])
        if marker[0] != expected:
            wrong+=1; previous=None; continue
        if first is None: first=taken
        if previous is not None and marker[1]!=previous[1]:
            return dict(ok=True, first_correct_ms=round(1000*(first-t)), advancing_ms=round(1000*(taken-t)),
                        first_frame=previous[1],second_frame=marker[1],samples=samples,
                        wrong_samples=wrong,unclassified_samples=unclassified)
        previous=marker
    return dict(ok=False, first_correct_ms=round(1000*(first-t)) if first else None, advancing_ms=None,
                samples=samples,wrong_samples=wrong,unclassified_samples=unclassified,last_channel=seen[-1] if seen else None)


def open_first():
    global start_index
    target=import_list(8)
    match=re.search(r'\bLAB(\d{5})A\b',caption(target),re.I)
    if not match:raise RuntimeError("controlled channel identity absent from selected row")
    start_index=int(match[1])
    start=now(); hit_visible(target,dock=True)
    allowed=clear_playback_intros(3.0)
    emit("cellular-dialog",shown=allowed)
    obs=optical("A",start,25); emit("first-live",**obs,engine=engine(),tone_at_output=sound.first("A",start))
    if not obs["ok"]:
        # Retry the same selection only if a fresh tree still contains that exact button.
        candidates=[n for n in tree().iter("node") if n.get("package")==PACKAGE and n.get("clickable")=="true" and
                    re.search(r"\bLAB%05dA\b"%start_index,caption(n),re.I)]
        if candidates and accessibility(candidates[0],"click"):
            start=now(); clear_playback_intros(3)
            obs=optical("A",start,20);emit("first-live-retry",method="same-channel-accessibility-click",**obs)
        if not obs["ok"]:raise RuntimeError("first channel has no verified moving picture")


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
                directions = ([1 if index<1 else -1] if batch=="spaced"
                              else ([1]*5 if index<3 else [-1]*5))
                t=now(); start_id=len(fixture.events)
                for move in directions:
                    last=now(); swipe(move,dims,125 if batch=="burst" else 185)
                    index=max(0,min(7,index+move))
                    if batch=="burst": time.sleep(.10)
                target="AB"[index%2]
                obs=optical(target,last,6.5)
                net=next((e for e in fixture.events[start_id:] if not e['independent'] and e['source']==target and e['status']==200),None)
                obs.update(orientation=orientation,screen=dims,mode=batch,number=i+1,target=target,
                           host_input_to_first_source_request_ms=round(1000*(net['t']-t)) if net else None,
                           first_sound_ms=sound.first(target,last),audio_method="two successive 20 ms windows at the emulator output",
                           first_source_response_complete_ms=round(1000*(net['end']-t)) if net else None)
                emit("zap",**obs); rows.append(obs)
                if batch=="spaced":
                    time.sleep(.55)
                # After a missed page, keep recording absolute intended targets; do not infer successful transitions.
            vals=sorted(x["advancing_ms"] for x in rows if x["ok"])
            emit("zap-summary",orientation=orientation,screen=dims,mode=batch,success=len(vals),total=n,
                 p50_ms=statistics.median(vals) if vals else None,p95_ms=vals[math.ceil(.95*len(vals))-1] if vals else None,
                 worst_ms=max(vals,default=None))
    adb("shell","settings","put","system","user_rotation","0")


def rec_control(pattern):
    try: return locate(pattern,1.5)
    except TimeoutError:
        w,h=size(); adb("shell","input","tap",str(w//2),str(h//2)); return locate(pattern,4)


def public_mp4():
    rows=adb("shell","content","query","--uri","content://media/external/video/media",
             "--projection","_id:mime_type")
    return {int(x) for x in re.findall(r"_id=(\d+), mime_type=video/mp4",rows)}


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
    return dict(duration_s=secs,requested_s=expected_duration,container=meta['format']['format_name'],
                video=video.get('codec_name'),audio=audio.get('codec_name'),markers=markers,sha256=digest,
                video_start_s=video.get('start_time'),audio_start_s=audio.get('start_time'))


def recordings():
    open_first()
    existing=public_mp4()
    created=[]
    for duration in (8,12,600):
        try:
            tap(rec_control(r"^REC$")); time.sleep(.6)
            rec_control(r"^STOP$|^Arrêter$")  # Confirmation that the UI entered the recording state.
            started=now()
            while now()-started<duration: time.sleep(min(1.,duration-(now()-started)) if now()-started<duration else 0)
            tap(rec_control(r"(?im)^\s*(?:STOP|Arrêter|REC\s*·\s*(?:tap to stop|appuie pour arrêter))\s*$"))
            deadline=now()+35; added=set()
            while now()<deadline and not added:
                added=public_mp4()-existing
                if not added: time.sleep(1)
            existing |= added
            evidence=[media_file(i,duration) for i in sorted(added)]
            emit("REC",requested_s=duration,public_items=len(added),files=evidence)
            created += list(added)
        except Exception as exc:
            emit("REC",requested_s=duration,error=type(exc).__name__); break
    adb("shell","am","force-stop",PACKAGE); launch()
    emit("REC-after-app-restart",total_created=len(created),present=sum(i in public_mp4() for i in created))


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
    log=adb("logcat","-d","-s","flutter:I","ExoPlayerImpl:I")
    candidates=re.findall(r'Moteur créé : (Media3|mpv)',log)
    return candidates[-1] if candidates else ("Media3 initialization in process logs" if "ExoPlayerImpl: Init" in log else None)


def state():
    try: pid=adb("shell","pidof",PACKAGE)
    except subprocess.CalledProcessError: pid=""
    codec=adb("shell","dumpsys","media.codec")
    return dict(process_alive=bool(pid), codec_components=sorted(set(re.findall(r'\b(?:c2|OMX)\.[\w.\-]+',codec)))[:20])


def endurance():
    open_first(); probes=[]; stop=threading.Event()
    worker=threading.Thread(target=independent,args=(stop,probes),daemon=True); worker.start()
    try:
        start=prior=now(); emit("soak-start",required_seconds=5400,first_channel="A",independent_probe_started=worker.is_alive()); last=None; outage=None; longest=0
        while now()-start<5400:
            frame=witness(screenshot()); observed=now()
            if frame and frame[0]=="A" and frame!=last:
                if outage is not None:
                    emit("freeze-end",duration_s=round(observed-outage,2)); outage=None
                last=frame; prior=observed
            gap=observed-prior; longest=max(longest,gap)
            if gap>6 and outage is None:
                outage=prior
                events=[e for e in fixture.events if not e['independent'] and e["source"] in ("A","B")]
                emit("freeze-observed",t_since_start_s=round(observed-start,2),last_frame=last,
                     independent=probes[-1] if probes else None,
                     last_source_event={k:events[-1][k] for k in ("status","kind","source","t")} if events else None,
                     sound_last_2s_ms=sound.first("A",observed-2),**state())
            emit("soak-sample",elapsed_s=round(observed-start,2),optical=frame,gap_s=round(gap,2),
                 independent=probes[-1] if probes else None)
            time.sleep(2.3)
        emit("soak-summary",duration_s=round(now()-start,2),longest_observed_gap_s=round(longest,2),
             independent_probes=len(probes),independent_frames=sum(bool(x['optical']) for x in probes))
        for seconds in (5,15,60):
            fixture.deny_until=now()+seconds
            time.sleep(seconds); t=now()
            obs=optical("A",t,45)
            emit("server-cut",seconds=seconds,**obs)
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
        emit("failure",stage=name,error=type(exc).__name__,ui=snapshot(),windows=forensic_state(),
             reason=str(exc) if type(exc) in (TimeoutError,RuntimeError) and "http" not in str(exc) else None)
        return False
    return True


with tempfile.TemporaryDirectory() as tmp:
    source_dir=Path(tmp)
    adb("install","-r",str(apk),timeout=120); isolate_app()
    installed=adb("shell","pm","path",PACKAGE).splitlines()[0].removeprefix("package:")
    installed_sha=adb("shell","sha256sum",installed).split()[0]
    with apk.open("rb") as f: expected=hashlib.file_digest(f,"sha256").hexdigest()
    if installed_sha != expected: raise RuntimeError("Installed APK file hash mismatch")
    emit("apk",sha256=installed_sha,source="self-authored 1080p16 HLS, A=440 Hz, B=880 Hz",
         optical_clock="host ADB command to receipt of second distinct on-screen counter; upper bound")
    adb("reverse",f"tcp:{PORT}",f"tcp:{PORT}")
    with Fixture(source_dir) as fixture, AudioProbe() as sound:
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
                scroll.measure("chains",emit,fixture,out)
                if witness(screenshot()):
                    emit("scroll-unexpected-playback",shelf="chains")
                adb("shell","input","keyevent","KEYCODE_BACK")
                locate("LABGROUP",12)
                scroll.measure("categories",emit,fixture,out)
                # Retourner au haut du catalogue pour ouvrir le rayon Cinéma.
                for _ in range(12):
                    try:
                        movies=locate(r"Movies|Films|Cinema",2);break
                    except TimeoutError: swipe(-1)
                else: raise TimeoutError("Movies shelf unavailable")
                tap(movies)
                locate(r"Lab Film",20)
                scroll.measure("movie-posters",emit,fixture,out)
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
