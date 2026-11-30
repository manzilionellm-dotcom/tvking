"""Fresh release install per dataset; record separately playable entry and committed count."""
import json
import os
import re
import time
import sqlite3
import subprocess
import tempfile
import threading
from pathlib import Path
from avd_smoke import adb,find,tap,controls,route_witness,optical_controls
from interval_probe import sample

pkg="com.sevenmotion.tv.seven_tv"
out=Path(os.environ["BENCH_EVIDENCE"])
count=int(os.environ["CATALOG_COUNT"])
mode=os.environ["CATALOG_PROTOCOL"]
records=[]
def note(name,**fields):
    records.append(dict(name=name,host_monotonic_ns=time.monotonic_ns(),**fields))
    (out/"catalogue-trial.json").write_text(json.dumps(records,indent=2))
    print("catalogue",name,fields,flush=True)

def fill_form():
    # Flutter's labels may be separate semantics nodes from the actual Android input.
    # Start on the confirmed edit node. The form handles the IME next action for Xtream.
    values=["http://127.0.0.1:18223/list.m3u"] if mode=="m3u" else ["http://127.0.0.1:18223","bench","bench"]
    entries=sorted([item for item in controls() if item[2].endswith("EditText")],key=lambda item:item[1][1])
    first=entries[0] if entries else find(r"m3u url|url m3u|server",30,edit=True)
    tap(first)
    for index,value in enumerate(values):
        if index:
            if len(entries)==3:
                if "mInputShown=true" in adb("shell","dumpsys","input_method").decode(errors="replace"):
                    adb("shell","input","keyevent","KEYCODE_BACK")
                current=sorted([i for i in controls() if i[2].endswith("EditText")],key=lambda i:i[1][1])
                if len(current)!=3: raise RuntimeError("Xtream field geometry changed")
                tap(current[index])
            else: adb("shell","input","keyevent","KEYCODE_TAB")
        adb("shell","input","text",value)
    if "mInputShown=true" in adb("shell","dumpsys","input_method").decode(errors="replace"):
        adb("shell","input","keyevent","KEYCODE_BACK")
    fields=[i for i in controls() if i[2].endswith("EditText")]
    confirmed=any(values[0] in i[0] for i in controls())
    if not confirmed:
        # Allow redacted or collapsed Android semantics; verify the submitted form independently at the provider.
        (out/"before-submit.png").write_bytes(adb("exec-out","screencap","-p"))
        note("URL not echoed by semantics", fields_observed=len(fields))
        return
    note("synthetic URL confirmed in edit control", fields_observed=len(fields))

def count_snapshot(db):
    try:
        rows=adb("shell",f"sqlite3 -readonly {db} 'SELECT count(*) FROM channels;'").decode().strip()
        if rows.isdigit(): return int(rows)
    except subprocess.SubprocessError: pass
    with tempfile.TemporaryDirectory() as work:
        paths=adb("shell","ls",db+"*").decode().splitlines()
        for candidate in paths:
            candidate=candidate.strip()
            if candidate not in [db,db+"-wal",db+"-shm"]:continue
            adb("pull",candidate,str(Path(work)/Path(candidate).name))
        dest=Path(work)/Path(db).name
        if not dest.exists(): raise RuntimeError("database absent")
        with sqlite3.connect(f"file:{dest}?mode=ro",uri=True) as conn:
            return conn.execute("select count(*) from channels").fetchone()[0]

def poll_database(start_ns):
    series=[]
    db=f"/data/user/0/{pkg}/app_flutter/tv_king.db"
    while (time.monotonic_ns()-start_ns)/1e9<150:
        before=time.monotonic_ns()
        try:
            rows=count_snapshot(db)
            result=dict(rows=rows,complete=rows==count)
        except (RuntimeError,sqlite3.Error,OSError,subprocess.SubprocessError) as err:
            result=dict(error=type(err).__name__)
        series.append(dict(begin_ns=before,end_ns=time.monotonic_ns(),**result))
        (out/"catalogue-count-series.json").write_text(json.dumps(dict(submit_ns=start_ns,expected=count,samples=series),indent=2))
        if result.get("complete"): break
        time.sleep(2)

def run():
    if adb("shell","getprop","ro.kernel.qemu").strip()!=b"1": raise RuntimeError("fresh AVD required")
    adb("root")
    adb("wait-for-device")
    adb("shell","svc","power","stayon","true")
    adb("shell","settings","put","system","screen_off_timeout","1800000")
    adb("shell","settings","put","secure","immersive_mode_confirmations","confirmed")
    adb("shell","input","keyevent","KEYCODE_WAKEUP")
    adb("shell","wm","dismiss-keyguard")
    route_witness()
    adb("shell","am","start","-W","-n",pkg+"/com.example.tv_king.MainActivity",timeout=60)
    if mode=="m3u":
        tap(find(r"m3u\s*/\s*url",90))
    else:
        tap(find(r"xtream codes",90))
    fill_form()
    button=find(r"sign in and load|connecter et charger",30)
    note("submit",expected_count=count,protocol=mode)
    watch=threading.Thread(target=poll_database,args=(records[-1]["host_monotonic_ns"],))
    tap(button)
    watch.start()
    live=find(r"(?:^|\n)(?:live(?: tv)?|direct)(?:\n|$)",120)
    note("usable home")
    tap(live)
    first=find(r"bench 00001",80)
    note("first selectable")
    tap(first)
    seen=[]
    until=time.monotonic()+60
    while time.monotonic()<until:
        obs,_=sample(adb)
        marker=obs["marker"]
        if marker and marker["channel"]==1 and (not seen or seen[-1]["marker"]["frame"]<marker["frame"]):seen.append(obs)
        if len(seen)>=3: break
    note("first source sampled",witnesses=seen)
    db=f"/data/user/0/{pkg}/app_flutter/tv_king.db"
    try:
        # sqlite3 executes a read transaction in the guest including its WAL.
        rows=count_snapshot(db)
        note("persisted count sampled",rows=rows,complete=rows==count)
    except Exception: note("completion counter unavailable")
    adb("shell","input","keyevent","KEYCODE_BACK")
    try:
        tap(find(r"^search$|^recherche$",25))
        field=find(r"^search$|recherche",edit=True)
        tap(field)
        query=f"Bench {count:05d}"
        adb("shell","input","text",query.replace(" ","%s"))
        note("last entry query sent",query=query)
        find(re.escape(query.lower())+r".*ch\s*0?[1-6]\b",40)
        note("last entry visible")
    except Exception as exc: note("search unconfirmed",reason=type(exc).__name__)

if __name__=="__main__":
    try: run()
    except Exception as exc:
        note("pilot incomplete",reason=str(exc)[:150])
        raise
