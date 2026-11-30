"""Fresh release APK on a disposable phone. Drive ordinary M3U controls and save only synthetic evidence."""
import csv
import io
import json
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

PKG="com.sevenmotion.tv.seven_tv"
out=Path(os.environ["BENCH_EVIDENCE"])
out.mkdir(parents=True,exist_ok=True)
events=[]


def adb(*args,timeout=25):
    return subprocess.check_output(["adb",*args],timeout=timeout,stderr=subprocess.DEVNULL)


def event(name,**data):
    events.append({"event":name,"host_monotonic_ns":time.monotonic_ns(),**data})
    (out/"emulator-events.json").write_text(json.dumps(events,indent=2))
    print(name,data,flush=True)


def controls():
    remote="/data/local/tmp/bench-ui.xml"
    try:
        adb("shell","uiautomator","dump",remote,timeout=9)
        nodes=ET.fromstring(adb("exec-out","cat",remote))
    except (subprocess.SubprocessError,ET.ParseError):
        return []
    visible=[]
    for node in nodes.iter("node"):
        labels="\n".join(node.get(k,"") for k in ("text","content-desc","hint")).lower().strip()
        box=list(map(int,re.findall(r"\d+",node.get("bounds",""))))
        if len(box)==4:
            visible.append((labels,box,node.get("class",""),node.get("clickable")=="true"))
    return visible


def optical_controls():
    raw=adb("exec-out","screencap","-p",timeout=30)
    words=subprocess.run(["tesseract","stdin","stdout","--psm","11","tsv"],input=raw,
                         capture_output=True,timeout=20,check=True)
    lines={}
    for w in csv.DictReader(io.StringIO(words.stdout.decode(errors="replace")),delimiter="\t"):
        if w["level"]=="5" and w["text"].strip():
            lines.setdefault((w["block_num"],w["par_num"],w["line_num"]),[]).append(w)
    result=[]
    for group in lines.values():
        boxes=[(int(w["left"]),int(w["top"]),int(w["width"]),int(w["height"])) for w in group]
        box=(min(x for x,y,w,h in boxes),min(y for x,y,w,h in boxes),
             max(x+w for x,y,w,h in boxes),max(y+h for x,y,w,h in boxes))
        result.append((" ".join(w["text"].lower() for w in group),box,"OCR",False))
    return result


def find(pattern, timeout=40, edit=False):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        items=controls()
        hits=[i for i in items if re.search(pattern,i[0],re.I) or edit and i[2].endswith("EditText")]
        if not hits:
            try:
                optical=optical_controls()
                hits=[i for i in optical if re.search(pattern,i[0],re.I)]
            except (OSError,subprocess.SubprocessError):
                pass
        if hits:
            return min(hits,key=lambda i:(not i[3],(i[1][2]-i[1][0])*(i[1][3]-i[1][1])))
        time.sleep(.5)
    raise RuntimeError("UI control unavailable: "+pattern)


def tap(item):
    l,t,r,b=item[1]
    adb("shell","input","tap",str((l+r)//2),str((t+b)//2))


def capture(name,secs):
    remote="/sdcard/bench-observation.mp4"
    proc=subprocess.Popen(["adb","shell","screenrecord","--size","960x540","--time-limit",str(secs),remote])
    return proc,remote,out/name


def main():
    event("device",model=adb("shell","getprop","ro.product.model").decode().strip(),
          sdk=adb("shell","getprop","ro.build.version.sdk").decode().strip(),
          qemu=adb("shell","getprop","ro.kernel.qemu").decode().strip())
    if adb("shell","getprop","ro.kernel.qemu").strip()!=b"1":
        raise RuntimeError("smoke requires a fresh disposable emulator")
    adb("reverse","tcp:18223","tcp:18223")
    adb("shell","settings","put","system","show_touches","1")
    adb("shell","settings","put","secure","immersive_mode_confirmations","confirmed")
    adb("shell","input","keyevent","KEYCODE_WAKEUP")
    adb("shell","wm","dismiss-keyguard")
    adb("shell","am","start","-W","-n",PKG+"/com.example.tv_king.MainActivity",timeout=120)
    event("launched")
    tap(find(r"m3u\s*/\s*url",90))
    field=find(r"m3u url|url m3u",edit=True)
    tap(field)
    adb("shell","input","text","http://127.0.0.1:18223/list.m3u")
    if not any("127.0.0.1:18223/list.m3u" in n[0] for n in controls()):
        raise RuntimeError("field did not retain synthetic URL")
    event("M3U URL entered")
    ime=adb("shell","dumpsys","input_method").decode(errors="replace")
    if "mInputShown=true" in ime:
        adb("shell","input","keyevent","BACK")
    tap(find(r"connect|connexion|ajouter|^add$|continuer|continue|import|sauvegarder|enregistrer|^save$"))
    event("source submitted")
    tap(find(r"(?:^|\n)(?:live(?: tv)?|direct)(?:\n|$)",90))
    event("live opened")
    target=find(r"bench 00001",55)
    proc,remote,file=capture("first-channel-screen.mp4",18)
    time.sleep(2)
    tap(target)
    event("channel 1 tapped",target_bounds=target[1])
    if proc.wait(timeout=45)!=0:
        raise RuntimeError("Android screenrecord failed")
    adb("pull",remote,str(file))
    event("capture saved; score only after visible touch and moving channel are confirmed")
    adb("shell","input","keyevent","BACK")
    event("back sent")

if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        event("incomplete",reason=str(exc)[:240])
        raise
