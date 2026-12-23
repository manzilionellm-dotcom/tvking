"""Use the official Televizo APK's manifest-declared M3U file import on a disposable phone."""
import io
import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path
from PIL import Image
from avd_smoke import adb, controls, optical_controls, tap
from locate import locate

out=Path(os.environ["BENCH_EVIDENCE"])/"televizo"
out.mkdir(exist_ok=True,parents=True)
events=[]
def record(name,**obj):
    events.append(dict(event=name,monotonic_ns=time.monotonic_ns(),**obj))
    (out/"events.json").write_text(json.dumps(events,indent=2))
    print("Televizo",name,obj,flush=True)

def configure_playlist(items):
    labels=[i[0] for i in items]
    if not any("link to the playlist" in l for l in labels):
        return False
    edits=sorted([i for i in items if i[2].endswith("EditText")],key=lambda i:i[1][1])
    if len(edits)<2:
        edits=[next((i for i in items if term in i[0]),None) for term in ("playlist name","link to the playlist")]
    if not all(edits[:2]): return False
    for field,text in zip(edits[:2],["OpticalBench","http://127.0.0.1:18223/list.m3u"]):
        tap(field)
        adb("shell","input","text",text)
        if "mInputShown=true" in adb("shell","dumpsys","input_method").decode(errors="replace"):
            adb("shell","input","keyevent","BACK")
        time.sleep(.4)
    check=controls()
    if not any("127.0.0.1:18223/list.m3u" in n[0] for n in check):
        record("playlist URL unconfirmed")
        return False
    record("playlist URL confirmed")
    for item in check:
        if re.search(r"^(save|done|confirm|save playlist|apply)$",item[0]):
            tap(item)
            return True
    # Televizo's phone form uses a checkmark action in the top toolbar.
    # Require a right-side clickable action; never pick a purchase/account action.
    hi=max(i[1][2] for i in check)
    buttons=[i for i in check if i[3] and i[1][0]>hi*.7 and i[1][1]<hi*.18 and
             not i[0] and i[2].endswith(("ImageButton","ImageView","Button","TextView"))]
    if len(buttons)==1:
        tap(buttons[0])
        record("playlist toolbar action",box=buttons[0][1])
        return True
    record("save control unconfirmed",toolbar_candidates=len(buttons))
    return False


def main():
    if adb("shell","getprop","ro.kernel.qemu").strip()!=b"1": raise RuntimeError("fresh AVD required")
    import avd_smoke
    avd_smoke.out=out
    pkg="com.ottplay.ottplay"
    adb("reverse","tcp:18223","tcp:18223")
    playlist=out/"bench.m3u"
    playlist.write_bytes(urllib.request.urlopen("http://127.0.0.1:18223/list.m3u",timeout=10).read())
    adb("push",str(playlist),"/sdcard/Download/optical.m3u")
    # Read permission for the local synthetic fixture only, on this empty AVD.
    subprocess.run(["adb","shell","pm","grant",pkg,"android.permission.READ_EXTERNAL_STORAGE"],capture_output=True,timeout=15)
    adb("shell","am","start","-W","-a","android.intent.action.VIEW","-d","file:///sdcard/Download/optical.m3u",
        "-t","audio/x-mpegurl","-n",pkg+"/.IntentFilterActivity",timeout=60)
    record("file import requested")
    allowed=[r"bench 00001",r"^group 1$",r"^opticalbench$",r"^all channels$",r"^optical(?:\.m3u)?$",r"^save(?: playlist)?$",
             r"^create playlist$",r"^new m3u playlist$",r"^add playlist$",r"^done$",r"^next$",r"^continue$",r"^allow$",r"^ok$",r"^skip$"]
    seen={}
    is_tv=b"android.software.leanback" in adb("shell","pm","list","features")
    tv_reopened=False
    previous=None
    filled=False
    for _ in range(18):
        raw=adb("exec-out","screencap","-p",timeout=60)
        im=Image.open(io.BytesIO(raw))
        fix=locate(im)
        if fix and previous and previous["channel"]==fix["channel"] and previous["frame"]<fix["frame"]:
            record("composited video advances",before=previous,after=fix)
            im.save(out/"moving-bench.png")
            if os.environ.get("BENCH_STARTUP")=="1":
                from startup import run
                from avd_smoke import find
                run(adb,out,find,tap,"Televizo")
            if os.environ.get("BENCH_MIXED")=="1":
                from mixed_zaps import run
                from avd_smoke import find
                run(adb,out,find,tap,"Televizo")
            if os.environ.get("BENCH_ENDURANCE")=="1":
                from endurance import run
                run(adb,out)
            if os.environ.get("BENCH_OUTAGES")=="1":
                from outage_suite import run
                run(adb,out)
            return
        previous=fix
        items=controls()
        try: items+=optical_controls()
        except (OSError,subprocess.SubprocessError): pass
        if not filled and any("link to the playlist" in i[0] for i in items):
            filled=True
            configure_playlist(items)
            time.sleep(2)
            continue
        if is_tv and filled and not tv_reopened and any(i[0].strip()=="opticalbench" for i in items) and not any("link to the playlist" in i[0] for i in items):
            adb("shell","am","start","-W","-n",pkg+"/.StartActivity",timeout=60)
            tv_reopened=True
            record("TV main opened after playlist setup")
            continue
        match=None
        for pattern in allowed:
            opts=[x for x in items if re.search(pattern,x[0],re.I)]
            if opts and seen.get(pattern,0)<2:
                match=(pattern,min(opts,key=lambda x:(not x[3],(x[1][2]-x[1][0])*(x[1][3]-x[1][1]))))
                break
        if match:
            pattern,item=match
            seen[pattern]=seen.get(pattern,0)+1
            tap(item)
            record("control tapped",control=pattern)
            if pattern=="^save(?: playlist)?$":
                time.sleep(2)
                adb("shell","am","start","-W","-n",pkg+"/.StartActivity",timeout=60)
                record("launcher reopened after file import")
        else:
            # Only include short, nonsensitive Android controls, without account/URLs or long IDs.
            labels=sorted({i[0] for i in items if re.fullmatch(r"[a-z ]{2,40}",i[0])})
            record("visible controls",labels=labels[:40])
        time.sleep(1.2)
    record("video layer unqualified")

if __name__=="__main__":
    try: main()
    except Exception as exc:
        record("incomplete",error=type(exc).__name__)
        raise
