"""Exercise REC under Android permission denial, low space and a process death during save.
Requires an isolated rooted x86-64 AVD. All application actions use the ordinary UI.
"""
import hashlib
import os
import selectors
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from audio_probe import AudioProbe
from extended_ui import *
from labui import PACKAGE,adb,launch,press,tap,locate,isolate_app,open_fixture_group,hit_visible,clear_playback_intros
from media_fixture import PORT,BASE
from recording_probe import fixture, checkpoints

START=r"(?im)^\s*REC\s*$"
STOP=r"(?im)^\s*(?:STOP|REC\s*·\s*(?:tap to stop|appuie pour arrêter))\s*$"

apk,out=map(Path,sys.argv[1:]);out.mkdir(parents=True,exist_ok=True);log=Log(out/"recording-failures.jsonl")
here=Path(__file__).resolve().parent


from public_store import visible as video_ids


def assert_phone():
    row=open_fixture_group(r"LABGROUP000",r"LAB00000A");hit_visible(row,dock=True);clear_playback_intros(3);observe("A",20)


def new_list():
    if os.environ.get("SEVEN_ROUTE_PRESET")=="1":
        from ui_state import wait_for_schema
        from poster_probe import screen,poster
        db='/data/user/0/'+PACKAGE+'/app_flutter/tv_king.db'
        wait_for_schema(db);adb('shell','am','force-stop',PACKAGE)
        adb('shell','/data/local/tmp/seven-seed-video',db,'8')
        uid=adb('shell','stat','-c','%u',db);assert uid.isdigit() and int(uid)>=10000
        adb('shell',f'chown {uid}:{uid} {db}*');launch()
        tile=None;limit=now()+30
        while now()<limit and tile is None:
            try:tile=poster(screen(),'movie')
            except (OSError,subprocess.SubprocessError):pass
            if tile is None:time.sleep(.4)
        if tile is not None:
            tap(tile);log.emit('channel-action',method='visible authored channel A logo')
        else:
            from ui_state import focus_channel
            try:focus_channel()
            except TimeoutError:
                row=open_fixture_group(r'LABGROUP000',r'LAB00000A');hit_visible(row,dock=True)
        clear_playback_intros(3)
        try:mark=observe("A",35)
        except TimeoutError:
            controls(START)
            mark={"frame":None,"previous":None}
        log.emit("phone-preview",first=mark.get("previous"),second=mark.get("frame"))
        log.emit("fixture-setup",method="blank disposable catalogue; real channel and REC buttons")
    else:
        source_form(r"Add an M3U list|Ajouter une liste M3U",[BASE+"/catalog/8.m3u"])
        dismiss_calibration(7);assert_phone()


def rec_button(pattern):
    from rec_ui import locate as optical_button
    try:return controls(pattern)
    except TimeoutError:
        clear_playback_intros(1)
        node=optical_button(pattern)
        if node is not None:return node
        return controls(pattern)
def start_rec():
    tap(rec_button(START));time.sleep(.5)
    rec_button(STOP)


def stop_rec():
    control=rec_button(STOP);before=now();tap(control);return before


def await_file(before,timeout=60):
    t=now()
    while now()-t<timeout:
        created=video_ids()-before
        if created:return created
        time.sleep(.7)
    return set()


def prove_file(index):
    path=work/f"rec-{index}.mp4"
    uri=f"content://media/external/video/media/{index}"
    with path.open("wb") as f:
        subprocess.run(["adb","exec-out","content","read","--uri",uri],stdout=f,check=True,timeout=60)
    with path.open("rb") as f:sha=hashlib.file_digest(f,"sha256").hexdigest()
    meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_format","-show_streams","-of","json",str(path)]))
    streams={s['codec_type']:s for s in meta['streams']}
    checks=[]
    for instant in (.25,1.4):
        raw=subprocess.check_output(["ffmpeg","-v","error","-ss",str(instant),"-i",str(path),"-frames:v","1",
                                     "-c:v","png","-threads","1","-f","image2pipe","pipe:1"])
        checks.append(witness(raw))
    tones=[]
    for instant in (.25,.75,1.25,1.75):
        pcm=subprocess.check_output(["ffmpeg","-v","error","-ss",str(instant),"-i",str(path),"-map","0:a:0","-t","0.2",
                                     "-ar","16000","-ac","1","-f","s16le","pipe:1"])
        tone=AudioProbe.classify(pcm)
        if tone:tones.append(tone)
    audio=tones[0] if len(tones)>=2 and len(set(tones))==1 else None
    result=dict(hash=sha,seconds=float(meta['format']['duration']),video=streams.get('video',{}).get('codec_name'),
                audio=streams.get('audio',{}).get('codec_name'),first_pts_av_s={s:streams[s].get('start_time') for s in streams},
                optical=checks,tone=audio,moving=all(checks) and checks[0]!=checks[1],valid_mp4='mp4' in meta['format']['format_name'])
    from aac_proof import cyclic_source
    result['aac_packet_proof']=cyclic_source(work/'A.mp4',path)
    return result


def denied_notifications():
    state=adb("shell","dumpsys","package",PACKAGE)
    denied=bool(re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=false',state))
    for wanted in (8,12,600):
        before=video_ids()
        start_rec()
        start=now()
        time.sleep(wanted)
        stop_dispatch=stop_rec()
        actual=now()-start
        saved_at=now();new=await_file(before,timeout=270);observed=now();publish_s=observed-saved_at
        results=[prove_file(i) for i in sorted(new)]
        for i,meta in zip(sorted(new),results):
            meta["av_checkpoints"]=checkpoints(work/f"rec-{i}.mp4",meta["seconds"])
        log.emit("API35-notification-denied",denied=denied,public_mp4=len(new),files=results,
                 requested_s=wanted,observed_stop_s=round(actual,3),stop_to_public_s=round(publish_s,3),stop_dispatch_to_public_observation_s=round(observed-stop_dispatch,3) if new else None,
                 storage_permission="MediaStore insertion by owner on API 35 requires no storage permission")
        if len(new)==1:
            saved[next(iter(new))]=results[0]['hash']


def low_storage():
    before=video_ids()
    from low_space import recording_volume
    def press_low(actual,mode):
        tap(rec_button(START))
        saw_warning=False
        try:locate(r"space|storage|espace|stockage",2);saw_warning=True
        except TimeoutError:pass
        stayed=False
        try:rec_button(START);stayed=True
        except TimeoutError:pass
        log.emit("low-space-REC",method=mode,remaining_bytes=actual,low_storage_message=saw_warning,
                 REC_still_available=stayed,new_mp4=len(video_ids()-before))
    with recording_volume() as available:
        if available is not None:
            press_low(available,"400 MiB filesystem measured at the exact app recording directory")
    if available is None:
        avail=int(adb("shell","df","-k","/data").splitlines()[-1].split()[-3])*1024
        release=avail-420*1024**2
        if release<=0 or shutil.disk_usage(work).free<release+1536*1024**2:
            log.emit("low-storage",blocked="isolated mount or safe reservation unavailable",available=avail);return
        reserve=adb("shell","mktemp","/data/local/tmp/seven-lab-space.XXXXXX")
        if not re.fullmatch(r"/data/local/tmp/seven-lab-space\.[a-zA-Z0-9]+",reserve):raise RuntimeError("unexpected reservation path")
        try:
            adb("shell","fallocate","-l",str(release),reserve,timeout=45)
            actual=int(adb("shell","df","-k","/data").splitlines()[-1].split()[-3])*1024
            if actual>=500*1024**2:raise RuntimeError("low-space condition not reached")
            press_low(actual,"disposable emulator data volume")
        finally:
            adb("shell","rm","-f",reserve)
    intact=bool(saved) and all(i in video_ids() and prove_file(i)['hash']==h for i,h in saved.items())
    log.emit("older-files-after-low-space",verified=len(saved),byte_identical=intact)


def interrupt_save():
    before=video_ids(); start_rec();time.sleep(14)
    binary=work/"seven-rec-interrupt"
    subprocess.run(["cc","-Os","-s","-static",str(here/"interruption.c"),"-o",str(binary)],check=True)
    adb("push",str(binary),"/data/local/tmp/seven-rec-interrupt")
    adb("shell","chmod","755","/data/local/tmp/seven-rec-interrupt")
    folder=f"/storage/emulated/0/Android/data/{PACKAGE}/files/Recordings"
    pid=adb("shell","pidof",PACKAGE).split()[0]
    proc=subprocess.Popen(["adb","shell","/data/local/tmp/seven-rec-interrupt",pid,folder],
                          text=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=1)
    try:
        with selectors.DefaultSelector() as poll:
            poll.register(proc.stdout,selectors.EVENT_READ)
            if not poll.select(8) or proc.stdout.readline().strip()!="armed":raise RuntimeError("staging watcher could not arm")
        stop_rec()
        line=proc.communicate(timeout=36)[0].strip()
        if line!="interrupted-on-staging-create":
            log.emit("interruption",injected=False,reason="No observed staging-file creation");return
        log.emit("interruption",injected=True,trigger="inotify IN_CREATE on private FFmpeg partial, verified LAB PID")
        launch();new=await_file(before)
        results=[prove_file(i) for i in sorted(new)]
        log.emit("interrupted-save-recovery",public_mp4=len(new),files=results)
        if len(new)==1:saved.update({next(iter(new)):results[0]['hash']})
    finally:
        if proc.poll() is None:proc.terminate()
        subprocess.run(["adb","shell","pkill","-x","seven-rec-inter"],capture_output=True)


def reboot_review():
    before=video_ids()
    adb("shell","am","force-stop",PACKAGE);adb("shell","svc","wifi","disable");adb("shell","svc","data","disable")
    adb("reboot")
    adb("wait-for-device",timeout=120)
    for _ in range(90):
        if adb("shell","getprop","sys.boot_completed")=="1":break
        time.sleep(2)
    else:raise TimeoutError("AVD reboot did not complete")
    adb("root");adb("wait-for-device");isolate_app()
    adb("shell","pm","revoke",PACKAGE,"android.permission.POST_NOTIFICATIONS")
    adb("shell","pm","set-permission-flags",PACKAGE,"android.permission.POST_NOTIFICATIONS","user-set","user-fixed")
    launch()
    adb("reverse",f"tcp:{PORT}",f"tcp:{PORT}")
    adb("shell","input","keyevent","KEYCODE_WAKEUP");adb("shell","wm","dismiss-keyguard")
    adb("shell","svc","wifi","enable")
    launch();time.sleep(7)
    again=video_ids()
    verified={i:prove_file(i)['hash']==h for i,h in saved.items() if i in again}
    log.emit("reboot-proof",preexisting_verified=len(saved),surviving_byte_identical=sum(verified.values()),
             duplicates_after_restart=len(again-before))
    if saved:
        index=next(iter(saved))
        adb("shell","am","start","-a","android.intent.action.VIEW","-d",
            f"content://media/external/video/media/{index}","-t","video/mp4","--grant-read-uri-permission")
        try:
            result=observe("A",12);log.emit("android-external-replay",pixels=result["frame"],ok=True)
        except TimeoutError:
            log.emit("android-external-replay",ok=False,reason="no confirmed advancing counter from viewer")


saved={}
with tempfile.TemporaryDirectory() as tmp:
    work=Path(tmp)
    log.emit("apk",sha256=prepare_apk(apk))
    adb("shell","pm","revoke",PACKAGE,"android.permission.POST_NOTIFICATIONS")
    adb("shell","pm","set-permission-flags",PACKAGE,"android.permission.POST_NOTIFICATIONS","user-set","user-fixed")
    launch()
    adb("reverse",f"tcp:{PORT}",f"tcp:{PORT}")
    with fixture(work):
        if log.try_stage("UI-import-and-play",new_list):
            log.try_stage("notification-refusal",denied_notifications)
            log.try_stage("low-storage-trigger",low_storage)
            log.try_stage("interrupt-trigger",interrupt_save)
            log.try_stage("reboot-and-replay",reboot_review)


def one_valid_public_recording(events):
    info=events[-1]
    if info["public_mp4"]!=1:
        return False
    f=info["files"][0]
    return f["valid_mp4"] and f["moving"] and f["tone"]=="A" and f["video"] and f["audio"]


assess(log, {
    "notification_denied": ("API35-notification-denied", lambda e: e[-1]["denied"] and one_valid_public_recording(e)),
    "two_short_and_ten_minutes": ("API35-notification-denied",lambda e: len(e)==3 and all(
        one_valid_public_recording([r]) and abs(r["files"][0]["seconds"]-r["observed_stop_s"])<=6 for r in e)),
    "marked_av_at_start_middle_end": ("API35-notification-denied",lambda e: len(e)==3 and all(
        len(r["files"][0]["av_checkpoints"])==3 and all(p["measured"] for p in r["files"][0]["av_checkpoints"]) for r in e)),
    "low_space_refusal": ("low-space-REC",lambda e: e[-1]["new_mp4"]==0 and e[-1]["REC_still_available"]),
    "older_files_intact": ("older-files-after-low-space",lambda e: e[-1]["verified"]>0 and e[-1]["byte_identical"]),
    "interruption_injected": ("interruption",lambda e: e[-1]["injected"]),
    "recovered_once": ("interrupted-save-recovery",one_valid_public_recording),
    "survived_reboot": ("reboot-proof",lambda e: e[-1]["preexisting_verified"]>0 and e[-1]["preexisting_verified"]==e[-1]["surviving_byte_identical"] and e[-1]["duplicates_after_restart"]==0),
    "viewed_in_android": ("android-external-replay",lambda e:e[-1]["ok"]),
})
