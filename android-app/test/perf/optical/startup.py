"""Measure observable startup milestones on an already configured emulator. Report upper bounds."""
import json
import re
import time
from interval_probe import sample

def run(adb,out,find,tap,player):
    pkg="com.sevenmotion.tv.seven_tv" if player=="ZUNO" else "com.ottplay.ottplay"
    component=pkg+("/com.example.tv_king.MainActivity" if player=="ZUNO" else "/.StartActivity")
    records=[]
    # Establish the catalogue/home as the baseline for warm resume.
    adb("shell","input","keyevent","KEYCODE_BACK")
    for mode in ("cold","warm"):
        for n in range(1,31):
            trial={"mode":mode,"trial":n,"status":"incomplete"}
            records.append(trial)
            try:
                if mode=="cold": adb("shell","am","force-stop",pkg)
                else: adb("shell","input","keyevent","KEYCODE_HOME")
                t=time.monotonic_ns()
                native=adb("shell","am","start","-W","-n",component,timeout=60).decode()
                trial["host_launch_ns"]=t
                m=re.search(r"TotalTime:\s*(\d+)",native)
                trial["android_activity_total_ms"]=int(m[1]) if m else None
                if player=="ZUNO":
                    live=find(r"(?:^|\n)(?:live(?: tv)?|direct)(?:\n|$)",30)
                    trial["usable_home_observed_by_s"]=(time.monotonic_ns()-t)/1e9
                    tap(live)
                else:
                    try:
                        group=find(r"^(group 1|all channels)$",10)
                        trial["usable_home_observed_by_s"]=(time.monotonic_ns()-t)/1e9
                        tap(group)
                    except RuntimeError:
                        pass
                ch=find(r"bench 00001",25)
                tap(ch)
                witnesses=[]
                until=time.monotonic()+25
                while time.monotonic()<until:
                    fix,_=sample(adb,timeout=25)
                    marker=fix["marker"]
                    if marker and marker["channel"]==1 and (not witnesses or marker["frame"]>witnesses[-1]["marker"]["frame"]):
                        witnesses.append(fix)
                    if len(witnesses)>=3: break
                trial["witnesses"]=witnesses
                if len(witnesses)<3: raise RuntimeError("moving first channel unavailable")
                trial["first_source_observed_by_s"]=(witnesses[0]["end_ns"]-t)/1e9
                trial["status"]="visible"
                adb("shell","input","keyevent","KEYCODE_BACK")
                if player=="ZUNO": adb("shell","input","keyevent","KEYCODE_BACK")
            except Exception as exc:
                trial["error"]=type(exc).__name__+": "+str(exc)[:100]
            (out/"startup-trials.json").write_text(json.dumps(records,indent=2))
            if trial["status"]!="visible": break
