"""Follow TiviMate's standard add-playlist screens using a synthetic, unauthenticated local URL."""
import io
import json
import re
import time
from PIL import Image
from avd_smoke import adb, controls, optical_controls, out, tap, route_witness
from locate import locate

def main():
    if b"television" not in adb("shell","pm","list","features"): raise RuntimeError("Android TV required")
    root=out/"tivimate"
    root.mkdir(exist_ok=True)
    route_witness()
    pkg="ar.tvplayer.tv"
    adb("shell","monkey","-p",pkg,"-c","android.intent.category.LEANBACK_LAUNCHER","1")
    log=[]
    previous=None
    entered=False
    clicks={}
    for step in range(25):
        time.sleep(2)
        im=Image.open(io.BytesIO(adb("exec-out","screencap","-p")))
        m=locate(im)
        if m and previous and m["channel"]==previous["channel"] and m["frame"]>previous["frame"]:
            log.append(dict(step=step,event="moving channel",markers=[previous,m]))
            im.save(root/"moving.png")
            (root/"events.json").write_text(json.dumps(log,indent=2))
            from outage_suite import run
            run(adb,root)
            return
        previous=m
        items=controls()
        try: items+=optical_controls()
        except Exception: pass
        labels=sorted({i[0] for i in items if re.fullmatch(r"[a-z0-9 /·-]{2,48}",i[0])})
        log.append(dict(step=step,labels=labels,marker=m))
        if step in (0,5,10,15,20,24): im.save(root/f"step-{step}.png")
        # Applicable to this disposable, account-free installation and our own generated programme.
        terms=any("terms of use" in i[0] for i in items)
        accept=next((i for i in items if i[0].strip()=="accept"),None)
        if terms and accept and not any("purchase" in i[0] and i[3] for i in items):
            tap(accept)
            log[-1]["event"]="standard first-run terms accepted for synthetic streams"
            (root/"events.json").write_text(json.dumps(log,indent=2))
            continue
        fields=[i for i in items if i[2].endswith("EditText")]
        ime=adb("shell","dumpsys","input_method").decode(errors="replace")
        if not entered and not fields and "mInputShown=true" in ime and any("enter url" in i[0] for i in items):
            adb("shell","input","text","http://127.0.0.1:18223/list.m3u")
            adb("shell","input","keyevent","KEYCODE_BACK")
            entered=True
            log[-1]["event"]="entered URL through active TV keyboard"
            (root/"events.json").write_text(json.dumps(log,indent=2))
            continue
        if not entered and fields:
            tap(fields[0])
            adb("shell","input","text","http://127.0.0.1:18223/list.m3u")
            adb("shell","input","keyevent","KEYCODE_ENTER")
            entered=True
            log[-1]["event"]="entered synthetic URL"
        else:
            for pattern in [r"bench 00001",r"^all channels$",r"^group 1$",r"^open playlist$",r"^done$",r"^next$",r"^enter url$",r"^m3u playlist$",r"^add playlist$",r"^skip$",r"^allow$",r"^ok$"]:
                if pattern==r"^next$" and any("enter url" in i[0] for i in items) and not entered: continue
                hits=[i for i in items if re.search(pattern,i[0])]
                if hits and clicks.get((pattern,tuple(labels)),0)<2:
                    tap(min(hits,key=lambda i:(not i[3],(i[1][2]-i[1][0])*(i[1][3]-i[1][1]))))
                    clicks[(pattern,tuple(labels))]=1+clicks.get((pattern,tuple(labels)),0)
                    log[-1]["event"]=pattern
                    break
        (root/"events.json").write_text(json.dumps(log,indent=2))
if __name__=="__main__": main()
