"""Shared external instrumentation for the already-running, isolated Android LAB emulator."""
from installed_apk import installed_digest
from xml.etree import ElementTree as ET
import hashlib
import io
import os
import json
import re
import subprocess
import time
from pathlib import Path
from PIL import Image
from labui import accessibility, choose, fields, hit_visible, open_fixture_group, set_field, clear_playback_intros, PACKAGE, adb, isolate_app, label, launch, locate, press, tap, tree
from media_fixture import witness

now=time.monotonic


def snapshot():
    return subprocess.check_output(["adb","exec-out","screencap","-p"],timeout=15)


def dimensions():
    return Image.open(io.BytesIO(snapshot())).size


def gesture(start=.78,end=.34):
    w,h=dimensions()
    adb("shell","input","swipe",str(w//2),str(int(start*h)),str(w//2),str(int(end*h)),"200")


def find(pattern,limit=7):
    for n in range(limit+1):
        try:return locate(pattern,2)
        except TimeoutError:
            if n==limit:raise
            gesture()


def controls(pattern):
    for _ in range(3):
        try:return locate(pattern,1.4)
        except TimeoutError:
            w,h=dimensions();adb("shell","input","tap",str(int(.47*w)),str(int(.54*h)))
    return locate(pattern,2)


def cells(minimum=1):
    try:
        from labui import fields
        return fields(minimum)
    except ImportError:
        deadline=now()+8
        while now()<deadline:
            nodes=[n for n in tree().iter("node") if n.get("package")==PACKAGE and n.get("class")=="android.widget.EditText"]
            if len(nodes)>=minimum:return nodes
            time.sleep(.1)
        raise TimeoutError("Editable fields unavailable")


def source_form(pattern, values):
    """Treat an open source sheet as the next state even when the IME hides its fields."""
    is_form = re.compile(r"My own source|Ma source personnelle|Ma propre source|Load my channels|Charger mes cha|M3U URL|URL M3U|Xtream server|Serveur Xtream", re.I)
    w,h=dimensions()
    limit=now()+70;last_open=0;opened=False
    while now()<limit:
        try: nodes=list(tree().iter("node"))
        except (ET.ParseError,subprocess.SubprocessError,OSError):
            nodes=[]
        local=[n for n in nodes if n.get("package")==PACKAGE]
        edit=[n for n in local if n.get("class")=="android.widget.EditText"]
        # This QA AVD is single-purpose. Only dismiss an Android notification request.
        sysnodes=[n for n in nodes if "permissioncontroller" in (n.get("package") or "")]
        if any(re.search("notifications?",label(n),re.I) for n in sysnodes):
            deny=next((n for n in sysnodes if (n.get("resource-id") or "").endswith("permission_deny_button") or
                      re.fullmatch(r"Don.t allow|Deny|Refuser|Ne pas autoriser",label(n),re.I)), None)
            if deny is not None:tap(deny);time.sleep(.5);continue
        if edit:
            opened=True;break
        if any(is_form.search(label(n)) for n in local):
            opened=True
            # The historic failure screen exposed the heading and mode tabs only at the bottom.
            # Swipe inside the sheet, away from the transparent backdrop.
            adb("shell","input","swipe",str(w//2),str(int(.93*h)),str(w//2),str(int(.38*h)),"430")
            time.sleep(.35);continue
        if not opened and now()-last_open>3:
            for n in local:
                if re.search(pattern,label(n),re.I) and n.get('enabled')=='true':
                    if not accessibility(n,'click'):hit_visible(n)
                    last_open=now();break
        time.sleep(.2)
    if not opened:raise TimeoutError("Personal source form was never visible")
    for index,value in enumerate(values):
        result=None
        for attempt in range(5):
            try:
                result=fields(index+1,timeout=2.5)[index];break
            except TimeoutError:
                # Hiding a shown IME reduces clipping without dismissing the sheet.
                from labui import ime_shown
                if ime_shown():adb("shell","input","keyevent","KEYCODE_BACK")
                else:adb("shell","input","swipe",str(w//2),str(int(.90*h)),str(w//2),str(int(.46*h)),"350")
                time.sleep(.3)
        if result is None:raise TimeoutError("An expected source edit field remained clipped")
        hit_visible(result)
        time.sleep(.35)
        # Each controlled source form is fresh and its placeholder is not stored text.
        # CLEAR is only necessary if the actual edit field contains another real value.
        if result.get("text") and not result.get("hint")==result.get("text"):
            accessibility(result,"set","")
        adb("shell","input","text",value)
        time.sleep(.3)
        if index == 0 and "127.0.0.1" not in label(fields(1)[0]):
            raise TimeoutError("Server text did not enter the first field")
        from labui import ime_shown
        if ime_shown():adb("shell","input","keyevent","KEYCODE_BACK");time.sleep(.35)
    for attempt in range(6):
        try:
            target=locate(r"Load my channels|Charger mes cha",2)
            if not accessibility(target,"click"):hit_visible(target)
            return
        except TimeoutError:
            from labui import ime_shown
            if ime_shown():adb("shell","input","keyevent","KEYCODE_BACK")
            else:adb("shell","input","swipe",str(w//2),str(int(.91*h)),str(w//2),str(int(.35*h)),"400")
    raise TimeoutError("Personal source validation button remained clipped")


def cast_fixture_phone(url, first=True):
    from ui_state import focus_channel,click
    if first and os.environ.get("SEVEN_ROUTE_PRESET")=="1":
        from ui_state import wait_for_schema
        db="/data/user/0/"+PACKAGE+"/app_flutter/tv_king.db"
        wait_for_schema(db)
        adb("shell","am","force-stop",PACKAGE)
        adb("shell","/data/local/tmp/seven-seed-video",db,"8")
        uid=adb("shell","stat","-c","%u",db);assert uid.isdigit() and int(uid)>=10000
        adb("shell",f"chown {uid}:{uid} {db}*")
        launch()
    elif first:
        source_form(r"Add an M3U list|Ajouter une liste M3U",[url]);dismiss_calibration(6)
    from poster_probe import poster,screen
    picnode=None;limit=now()+18
    while now()<limit:
        try:picnode=poster(screen(),"movie")
        except (OSError,subprocess.SubprocessError):picnode=None
        if picnode is not None:break
        time.sleep(.45)
    if picnode is not None:
        tap(picnode);clear_playback_intros(3)
    else:
        try:focus_channel()
        except TimeoutError:
            click(open_fixture_group("LABGROUP000",r"LAB00000A"));clear_playback_intros(3)
    try:return observe("A",25)
    except TimeoutError:
        # Record optical failure separately then exercise the receiver control if it exists.
        try:controls(r"Send to a TV|Casting.*manage|Envoyer.*télé|Diffusion.*gérer")
        except TimeoutError:
            from cast_glyph import find as cast_icon
            if cast_icon(screen())[0] is None:raise
        return dict(previous=None,frame=None,optical=False)
def engine_anchor():
    import uuid
    token = uuid.uuid4().hex
    adb("shell", "log", "-t", "SevenLabCut", token)
    return token


def player_at(anchor):
    """Report only engine labels produced by the app PID after the route action."""
    pid = adb("shell", "pidof", PACKAGE).split()
    lines = adb("logcat", "-d", "-v", "threadtime", "SevenLabCut:I", "flutter:I", "ExoPlayerImpl:I", "*:S").splitlines()
    index = next((i for i, line in enumerate(lines) if anchor in line), None)
    if not pid or index is None: return None
    lines = [line for line in lines[index + 1:] if len(line.split()) > 5 and line.split()[2] in pid]
    new = [m[1] for line in lines if (m := re.search(r"Moteur créé\s*:\s*(Media3|mpv)", line))]
    versions = [m[1] for line in lines if "ExoPlayerImpl" in line and "Init " in line and
                (m := re.search(r"AndroidXMedia3/([0-9.]+)", line))]
    if new or versions: return dict(engine=new[-1] if new else "Media3", media3=versions[-1] if versions else None)
    return None


def write_field(node,value):
    try:
        from labui import enter
        enter(node,value)
    except ImportError:
        tap(node)
        time.sleep(.22)
        adb("shell","input","text",value)
        adb("shell","input","keyevent","KEYCODE_BACK")
        time.sleep(.3)


def dismiss_calibration(timeout=10):
    deadline=now()+timeout
    while now()<deadline:
        nodes=list(tree().iter("node"))
        if any(re.search(r"Source added|Source ajoutée|Optimize now|Optimiser maintenant",label(n),re.I) for n in nodes):
            press(r"(?im)^\s*(?:Later|Plus tard)\s*$",5)
            return True
        time.sleep(.12)
    return False


def grant_cellular_dialog():
    try:locate(r"^Cellular data$|Données mobiles",1.5)
    except TimeoutError:return False
    try:press(r"warn me again|Ne plus",2)
    except TimeoutError:pass
    press(r"^Continue$|^Continuer$",3);return True


def observe(expected,timeout=12):
    start=now();old=None;first=None;handled=False;dialog=False
    while now()-start<timeout:
        try:
            found=witness(snapshot())
        except (subprocess.SubprocessError, OSError):
            found=None
        if found and found[0]==expected:
            if first is None:first=now()
            if old and old!=found:
                return dict(channel=expected,frame=found[1],previous=old[1],observed_at=now(),first=first,cellular_dialog=dialog)
            old=found
        if not found and not handled and now()-start>2:
            dialog=bool(clear_playback_intros(2)); handled=True
    from native_capture import AndroidCapture
    readback = AndroidCapture(lambda *args, **kwargs: None).recorder(witness)
    prev = None
    for mark in readback.get("markers", []):
        if mark and mark[0] == expected and prev and mark[1] != prev[1]:
            return dict(channel=expected,frame=mark[1],previous=prev[1],observed_at=now(),
                        first=first,cellular_dialog=dialog,method="composed-display-video")
        prev = mark if mark and mark[0] == expected else None
    raise TimeoutError("advancing controlled optical marker unavailable")


def home():
    adb("shell","am","force-stop",PACKAGE);launch()


def prepare_apk(path):
    if "1" not in (adb("shell","getprop","ro.kernel.qemu"), adb("shell","getprop","ro.boot.qemu")): raise RuntimeError("test requires an ephemeral Android emulator")
    adb("install","-r",str(path),timeout=130)

    with path.open("rb") as f:digest=hashlib.file_digest(f,"sha256").hexdigest()
    if installed_digest(PACKAGE,digest,path.stat().st_size)!=digest:raise RuntimeError("installed package hash mismatch")
    adb("shell","pm","clear",PACKAGE);isolate_app()
    adb("shell","pm","grant",PACKAGE,"android.permission.POST_NOTIFICATIONS")
    launch()
    return digest


class Log:
    def __init__(self,path):self.path=path
    def emit(self,stage,**values):
        with self.path.open("a") as f:f.write(json.dumps(dict(t=now(),stage=stage,**values))+"\n")
    def try_stage(self,stage,fn):
        try:fn();return True
        except Exception as exc:
            from screen_audit import snapshot as safe_tree,forensic_state
            self.emit(stage,ok=False,error=type(exc).__name__,ui=safe_tree(),windows=forensic_state(),
                      detail=str(exc) if isinstance(exc,TimeoutError) else None)
            return False


def assess(log, conditions):
    """Keep a missing observation distinct from a measured failure, and fail the CI job for either."""
    records = [json.loads(line) for line in log.path.read_text().splitlines() if line]
    verdict = {}
    for name, (stage, predicate) in conditions.items():
        events = [record for record in records if record["stage"] == stage]
        if not events:
            verdict[name] = "unmeasured"
        else:
            try:
                verdict[name] = "passed" if predicate(events) else "failed"
            except (KeyError, IndexError, TypeError):
                verdict[name] = "unmeasured"
    (log.path.parent/(log.path.stem+"-summary.json")).write_text(json.dumps(verdict, indent=2)+"\n")
    if any(value != "passed" for value in verdict.values()):
        raise SystemExit(1)
