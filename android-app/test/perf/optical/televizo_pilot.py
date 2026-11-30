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

def main():
    if adb("shell","getprop","ro.kernel.qemu").strip()!=b"1": raise RuntimeError("fresh AVD required")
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
    allowed=[r"bench 00001",r"^group 1$",r"^all channels$",r"^optical(?:\.m3u)?$",r"^save(?: playlist)?$",
             r"^create playlist$",r"^new m3u playlist$",r"^add playlist$",r"^done$",r"^next$",r"^continue$",r"^allow$",r"^ok$",r"^skip$"]
    seen={}
    previous=None
    for _ in range(18):
        raw=adb("exec-out","screencap","-p")
        im=Image.open(io.BytesIO(raw))
        fix=locate(im)
        if fix and previous and previous["channel"]==fix["channel"] and previous["frame"]<fix["frame"]:
            record("composited video advances",before=previous,after=fix)
            im.save(out/"moving-bench.png")
            return
        previous=fix
        items=controls()
        try: items+=optical_controls()
        except (OSError,subprocess.SubprocessError): pass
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
