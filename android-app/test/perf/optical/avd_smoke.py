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
    from PIL import Image
    raw=adb("exec-out","screencap","-p",timeout=40)
    image=Image.open(io.BytesIO(raw)).convert("L")
    original_size=image.size
    image.thumbnail((1280,1280))
    scale_x=original_size[0]/image.width
    scale_y=original_size[1]/image.height
    encoded=io.BytesIO()
    image.save(encoded,format="PPM")
    try:
        words=subprocess.run(["tesseract","stdin","stdout","--psm","11","tsv"],input=encoded.getvalue(),
                             env={**os.environ,"OMP_THREAD_LIMIT":"1"},capture_output=True,timeout=25,check=True)
    except subprocess.TimeoutExpired:
        return []
    lines={}
    for w in csv.DictReader(io.StringIO(words.stdout.decode(errors="replace")),delimiter="\t"):
        if w["level"]=="5" and w["text"].strip():
            lines.setdefault((w["block_num"],w["par_num"],w["line_num"]),[]).append(w)
    result=[]
    for group in lines.values():
        boxes=[(int(w["left"]),int(w["top"]),int(w["width"]),int(w["height"])) for w in group]
        box=(min(x for x,y,w,h in boxes),min(y for x,y,w,h in boxes),
             max(x+w for x,y,w,h in boxes),max(y+h for x,y,w,h in boxes))
        mapped=(round(box[0]*scale_x),round(box[1]*scale_y),round(box[2]*scale_x),round(box[3]*scale_y))
        result.append((" ".join(w["text"].lower() for w in group),mapped,"OCR",False))
    return result


def find(pattern, timeout=40, edit=False):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        items=controls()
        dismiss=[x for x in items if x[0] in ("got it","compris")]
        if dismiss:
            tap(dismiss[0])
            time.sleep(.5)
            continue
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
    # Retain short ordinary UI labels from the disposable emulator, never input values.
    safe=sorted({x[0] for x in items if re.fullmatch(r"[a-z ]{2,35}",x[0])})
    event("last visible controls",labels=safe[:35])
    raise RuntimeError("UI control unavailable: "+pattern)


def tap(item):
    l,t,r,b=item[1]
    adb("shell","input","tap",str((l+r)//2),str((t+b)//2))


def capture(name,secs):
    remote="/sdcard/bench-observation.mp4"
    proc=subprocess.Popen(["adb","shell","screenrecord","--size","960x540","--time-limit",str(secs),remote])
    return proc,remote,out/name


def route_witness():
    adb("reverse","tcp:18223","tcp:18223")
    wire=subprocess.run(["adb","shell","toybox","nc","-w","4","127.0.0.1","18223"],
                         input=b"GET /health HTTP/1.0\r\nHost: bench\r\n\r\n",
                         capture_output=True,timeout=12)
    if b"BENCH_HEALTH" not in wire.stdout:
        wire=subprocess.run(["adb","shell",r"(printf 'GET /health HTTP/1.0\r\nHost: bench\r\n\r\n'; sleep 1) | toybox nc -w 4 127.0.0.1 18223"],
                            capture_output=True,timeout=12)
    if b"BENCH_HEALTH" not in wire.stdout:
        raise RuntimeError("Android guest cannot reach the fixture")
    event("guest HTTP endpoint verified")


def main():
    event("device",model=adb("shell","getprop","ro.product.model").decode().strip(),
          sdk=adb("shell","getprop","ro.build.version.sdk").decode().strip(),
          qemu=adb("shell","getprop","ro.kernel.qemu").decode().strip())
    if adb("shell","getprop","ro.kernel.qemu").strip()!=b"1":
        raise RuntimeError("smoke requires a fresh disposable emulator")
    adb("reverse","tcp:18223","tcp:18223")
    adb("shell","svc","power","stayon","true")
    adb("shell","settings","put","system","screen_off_timeout","1800000")
    adb("shell","svc","wifi","disable")
    if b"android.hardware.telephony" in adb("shell","pm","list","features"):
        adb("shell","svc","data","disable")
    adb("shell","settings","put","system","show_touches","1")
    adb("shell","settings","put","secure","immersive_mode_confirmations","confirmed")
    adb("shell","input","keyevent","KEYCODE_WAKEUP")
    adb("shell","wm","dismiss-keyguard")
    route_witness()
    adb("shell","am","start","-W","-n",PKG+"/com.example.tv_king.MainActivity",timeout=120)
    event("launched")
    try:
        if os.environ.get("BENCH_TV")=="1":
            tap(find(r"another method|add my source|add source",55))
        tap(find(r"m3u\s*/\s*url",90))
        field=find(r"m3u url|url m3u",edit=True)
        tap(field)
        adb("shell","input","text","http://127.0.0.1:18223/list.m3u")
        if not any("127.0.0.1:18223/list.m3u" in n[0] for n in controls()):
            raise RuntimeError("field did not retain synthetic URL")
        event("M3U URL entered")
        ime=adb("shell","dumpsys","input_method").decode(errors="replace")
        if "mInputShown=true" in ime:
            adb("shell","input","keyevent","KEYCODE_BACK")
        button=find(r"sign in and load|connecter et charger|connexion et chargement",30)
        tap(button)
        event("M3U submit button tapped")
        live=find(r"(?:^|\n)(?:live(?: tv)?|direct)(?:\n|$)",45)
        event("M3U catalogue opened through user interface")
    except (RuntimeError,subprocess.SubprocessError) as err:
        event("manual import unconfirmed",reason=str(err))
        from seed_avd import seed
        seed()
        route_witness()
        adb("shell","am","start","-W","-n",PKG+"/com.example.tv_king.MainActivity",timeout=120)
        live=find(r"(?:^|\n)(?:live(?: tv)?|direct)(?:\n|$)",90)
        event("catalogue diagnostic fallback")
    route_witness()
    tap(live)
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
    # Inspect the composited output before attempting any subsequent zap.
    from PIL import Image
    from locate import locate
    def witness():
        return locate(Image.open(io.BytesIO(adb("exec-out","screencap","-p",timeout=35))))
    held=[]
    for _ in range(3):
        held.append(witness())
        time.sleep(.15)
    event("composition sampled",markers=held)
    if len({m["frame"] for m in held if m and m["channel"]==1})>=2:
        if os.environ.get("BENCH_OUTPUT_AUDIO")=="1":
            from output_audio import run
            run(adb,out)
        elif os.environ.get("BENCH_P2")=="1":
            from mobile_features import recording
            recording()
        elif os.environ.get("BENCH_STARTUP")=="1":
            from startup import run
            run(adb,out,find,tap,"ZUNO")
        elif os.environ.get("BENCH_MIXED")=="1":
            from mixed_zaps import run
            run(adb,out,find,tap,"ZUNO")
        elif os.environ.get("BENCH_ENDURANCE")=="1":
            from endurance import run
            run(adb,out)
        else:
            from interval_probe import run
            run(adb,out)
        if os.environ.get("BENCH_OUTAGES")=="1":
            from outage_suite import run as outages
            outages(adb,out)
    else:
        event("video layer unqualified",reason="no two moving CH01 markers in three screenshots")
        # A second emulator rendering path may distinguish black Android captures.
        result=subprocess.run(["adb","emu","screenrecord","screenshot",str(out/"emulator-display.png")],capture_output=True,timeout=20)
        if (out/"emulator-display.png").is_file():
            event("emulator framebuffer",marker=locate(Image.open(out/"emulator-display.png")))
        else:
            event("emulator framebuffer unavailable",returncode=result.returncode)
    adb("shell","input","keyevent","BACK")
    event("back sent")

if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        event("incomplete",reason=str(exc)[:240])
        raise
