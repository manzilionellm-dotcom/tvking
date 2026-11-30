"""Fresh release install per dataset; record separately playable entry and committed count."""
import json
import os
import re
import time
from pathlib import Path
from avd_smoke import adb,find,tap,controls,route_witness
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

def fill(pattern,value):
    field=find(pattern,30)
    tap(field)
    adb("shell","input","text",value)
    if "mInputShown=true" in adb("shell","dumpsys","input_method").decode(errors="replace"):
        adb("shell","input","keyevent","KEYCODE_BACK")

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
        fill(r"m3u url|url m3u","http://127.0.0.1:18223/list.m3u")
    else:
        tap(find(r"xtream codes",90))
        fill(r"^server$|^serveur$","http://127.0.0.1:18223")
        fill(r"^username$|^identifiant$","bench")
        fill(r"^password$|^mot de passe$","bench")
    button=find(r"sign in and load|connecter et charger",30)
    note("submit",expected_count=count,protocol=mode)
    tap(button)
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
        rows=adb("shell",f"sqlite3 -readonly {db} 'SELECT count(*) FROM channels;'").decode().strip()
        if rows.isdigit(): note("persisted count sampled",rows=int(rows),complete=int(rows)==count)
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
