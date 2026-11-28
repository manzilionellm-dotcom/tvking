"""Shared external instrumentation for the already-running, isolated Android LAB emulator."""
import hashlib
import io
import json
import re
import subprocess
import time
from pathlib import Path
from PIL import Image
from labui import open_fixture_group, clear_playback_intros, PACKAGE, adb, isolate_app, label, launch, locate, press, tap, tree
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
        found=witness(snapshot())
        if found and found[0]==expected:
            if first is None:first=now()
            if old and old!=found:
                return dict(channel=expected,frame=found[1],previous=old[1],observed_at=now(),first=first,cellular_dialog=dialog)
            old=found
        if not found and not handled and now()-start>2:
            dialog=grant_cellular_dialog(); handled=True
    raise TimeoutError("advancing controlled optical marker unavailable")


def home():
    adb("shell","am","force-stop",PACKAGE);launch()


def prepare_apk(path):
    if "1" not in (adb("shell","getprop","ro.kernel.qemu"), adb("shell","getprop","ro.boot.qemu")): raise RuntimeError("test requires an ephemeral Android emulator")
    adb("install","-r",str(path),timeout=130)
    installed=adb("shell","pm","path",PACKAGE).splitlines()[0].removeprefix("package:")
    with path.open("rb") as f:digest=hashlib.file_digest(f,"sha256").hexdigest()
    if adb("shell","sha256sum",installed).split()[0]!=digest:raise RuntimeError("installed package hash mismatch")
    adb("shell","pm","clear",PACKAGE);isolate_app()
    adb("shell","pm","set-permission-flags",PACKAGE,"android.permission.POST_NOTIFICATIONS","user-set","user-fixed")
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
