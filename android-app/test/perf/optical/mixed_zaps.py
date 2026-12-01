"""Common six-channel transition plan; bracket Android touch and read the compositor's monotonic clock."""
import csv
import io
import json
import os
import re
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from PIL import Image,ImageOps
from campaign import transitions
from track_capture import track

def clock_offset(clip,rows):
    offsets=[]
    anchors=[]
    for i in [3,len(rows)//4,len(rows)//2,3*len(rows)//4,len(rows)-3]:
        shot=subprocess.run(["ffmpeg","-v","error","-i",str(clip),"-vf",f"select=eq(n\\,{i})",
                             "-frames:v","1","-c:v","png","-f","image2pipe","-"],capture_output=True,check=True)
        im=Image.open(io.BytesIO(shot.stdout))
        for y in (0,im.height-75):
            crop=im.crop((0,y,im.width,y+75)).resize((im.width*2,150))
            buf=io.BytesIO()
            crop.save(buf,format="PNG")
            words=subprocess.run(["tesseract","stdin","stdout","--psm","6"],input=buf.getvalue(),capture_output=True).stdout.decode(errors="replace")
            match=re.search(r"(?<!\d)(\d{10,16})\s*[fF]\s*=",words)
            if not match: continue
            value=int(match[1])/1e9
            point=float(rows[i]["capture_pts_s"])
            anchors.append(dict(frame=i,guest_frame_s=value,pts_s=point))
            offsets.append(value-point)
            break
    if len(offsets)<3: return None,anchors
    med=statistics.median(offsets)
    agree=[x for x in offsets if abs(x-med)<.020]
    if len(agree)<3: return None,anchors
    return (min(agree)-.002,max(agree)+.002),anchors

def run(adb,out,find,tap,player):
    report=[]
    current=1
    adjacent=os.environ.get("BENCH_ADJACENT")=="1"
    old_storage=out/("adjacent" if adjacent else "mixed")
    old_storage.mkdir(exist_ok=True,parents=True)
    from avd_smoke import controls,optical_controls
    def select_item(target):
        group=(target-1)%3+1
        channel=rf"bench\s*0*{target}(?![0-9])"
        try: return find(channel,4)
        except RuntimeError: pass
        for attempt in range(3):
            items=controls()
            if not any(re.search(rf"\bgroup\s*{group}(?![0-9])",item[0]) for item in items):
                items+=optical_controls()
            for item in items:
                if re.search(rf"\bgroup\s*{group}(?![0-9])",item[0]):
                    tap(item)
                    try: return find(channel,8)
                    except RuntimeError: break
            else:
                if player=="Televizo":
                    back=next((it for it in items if "navigate up" in it[0]),None)
                    if back: tap(back)
                    else: adb("shell","input","keyevent","KEYCODE_BACK")
                else:
                    # Walk down the dedicated category rail, which also contains pinned sections.
                    h=max((it[1][3] for it in items),default=1080)
                    w=max((it[1][2] for it in items),default=1920)
                    adb("shell","input","swipe",str(w//7),str(h*3//4),str(w//7),str(h//3),"450")
        items=controls()+optical_controls()
        if player=="ZUNO" and any("search" in it[0] for it in items):
            tap(find(r"search|recherche",8))
            keyboard={it[0]:it for it in controls() if it[0] in "0123456789" and len(it[0])==1}
            query=f"{target:05d}"
            if all(key in keyboard for key in query):
                for key in query:
                    tap(keyboard[key])
            else:
                tap(find(r"search|recherche",8,edit=True))
                adb("shell","input","text",query)
            try: return find(channel,10)
            except RuntimeError:pass
        (old_storage/f"missing-{target}.png").write_bytes(adb("exec-out","screencap","-p"))
        labels=[it[0][:80] for it in controls()+optical_controls() if not re.search(r"https?://|@",it[0])]
        (old_storage/f"missing-{target}.json").write_text(json.dumps(labels,indent=2))
        raise RuntimeError(f"target channel {target} unavailable in visible navigation")
    with tempfile.TemporaryDirectory() as work:
        plan=[(1,i,1 if i%2 else 3,3 if i%2 else 1) for i in range(1,1+int(os.environ.get("BENCH_ADJACENT_COUNT","100")))] if adjacent else transitions()[:int(os.environ.get("BENCH_MIXED_COUNT","100"))]
        selected_block=os.environ.get("BENCH_MIXED_BLOCK")
        if selected_block and not adjacent:
            plan=[entry for entry in plan if entry[0]==int(selected_block)]
        for block,step,_,target,*flags in plan:
            if step==1 and current!=1:
                adb("shell","input","keyevent","KEYCODE_BACK")
                tap(find(r"^group 1$",25))
                tap(find(r"bench 00001",25))
                time.sleep(10)
                current=1
            id=f"b{block}-s{step:02}"
            if adjacent:
                action="input keyevent "+("KEYCODE_DPAD_DOWN" if step%2 else "KEYCODE_DPAD_UP")
            else:
                adb("shell","input","keyevent","KEYCODE_BACK")
                item=select_item(target)
                x1,y1,x2,y2=item[1]
                action=f"input tap {(x1+x2)//2} {(y1+y2)//2}"
            remote="/sdcard/bench-zap.mp4"
            proc=subprocess.Popen(["adb","shell","screenrecord","--show-frame-time","--monotonic-time",
                                    "--size","960x540","--time-limit","25",remote],stdout=subprocess.DEVNULL)
            time.sleep(4)
            brackets=adb("shell",f"/data/local/tmp/bench-clock; {action}; /data/local/tmp/bench-clock").decode().splitlines()
            lo,hi=[int(x)/1e9 for x in brackets if x.strip().isdigit()]
            if proc.wait(timeout=45): raise RuntimeError("compositor capture failed")
            clip=Path(work)/"trial.mp4"
            adb("pull",remote,str(clip),timeout=45)
            datafile=old_storage/(id+"-frames.csv")
            track(clip,datafile)
            rows=list(csv.DictReader(datafile.open()))
            offset,anchors=clock_offset(clip,rows)
            if offset is None:
                from overlay_clock import read_clock
                offset,anchors=read_clock(clip,rows,lo)
            data=dict(block=block,step=step,previous=current,target=target,press_lo_s=lo,press_hi_s=hi,
                      calibration=anchors,offset_s=offset,status="capture_invalid",source="display recording")
            report.append(data)
            preplay=bool(offset and any(r["channel"]==str(target) and float(r["capture_pts_s"])+offset[1]<lo for r in rows))
            data["target_visible_before_input"]=preplay
            if preplay: data["status"]="target_already_previewing"
            if offset and not preplay:
                # Reject captures lacking a pre-input frame or a visible post-input frame.
                if float(rows[0]["capture_pts_s"])+offset[1]<=lo and float(rows[-1]["capture_pts_s"])+offset[0]>hi:
                    good=[]
                    for index,r in enumerate(rows):
                        pts=float(r["capture_pts_s"])
                        if pts+offset[0]<hi or r["channel"]!=str(target) or (adjacent and float(r["cell_px"] or 0)<12):
                            good=[]
                            continue
                        value=int(r["frame"])
                        if good and pts-good[-1][1]>.22: good=[]
                        if not good or value>good[-1][2]: good.append((index,pts,value))
                        if len(good)>=3:
                            first=good[-3]
                            earliest=next((k for k in range(first[0]) if rows[k]["channel"]==str(target)),first[0])
                            previous=float(rows[max(0,earliest-1)]["capture_pts_s"])
                            data.update(status="bounded_success",lower_s=max(0,previous+offset[0]-hi),
                                        upper_s=max(0,first[1]+offset[1]-lo),frame=first[2],
                                        marker_width_px=float(rows[first[0]]["cell_px"])*42)
                            break
                    if data["status"]=="capture_invalid" and float(rows[-1]["capture_pts_s"])+offset[0]>=hi+15:
                        data["status"]="unconfirmed_target"
            if adjacent:
                shutil.copyfile(clip,old_storage/(id+".mp4"))
            elif step<=2 or data["status"]!="bounded_success" or (data.get("upper_s",0)>8 and not (old_storage/"slow.mp4").exists()):
                dest=old_storage/(id+".mp4" if step<=2 or data["status"]!="bounded_success" else "slow.mp4")
                shutil.copyfile(clip,dest)
            (old_storage/"trials.json").write_text(json.dumps(report,indent=2))
            print(player,id,data["status"],data.get("lower_s"),data.get("upper_s"),flush=True)
            if data["status"]!="bounded_success":
                recent=[row for row in rows[-10:] if row["channel"]==str(target)]
                seen={int(row["frame"]) for row in recent}
                if len(seen)<3:
                    # Keep the scored deadline. Only validate the start state for the next command.
                    from interval_probe import sample
                    recovery=[]
                    stop=time.monotonic()+60
                    last=None
                    while time.monotonic()<stop:
                        observed,shot=sample(adb)
                        recovery.append(observed)
                        marker=observed["marker"]
                        if marker and marker["channel"]==target:
                            if last is not None and marker["frame"]>last:
                                (old_storage/(id+"-late-baseline.png")).write_bytes(shot)
                                break
                            last=marker["frame"]
                        else:
                            last=None
                    else:
                        (old_storage/(id+"-next-baseline.json")).write_text(json.dumps(recovery,indent=2))
                        break
                    (old_storage/(id+"-next-baseline.json")).write_text(json.dumps(recovery,indent=2))
            current=target
