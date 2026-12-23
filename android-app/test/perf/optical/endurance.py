"""Record each emulator playback bout for 90 min; score only sampled video and account for capture gaps."""
import csv
import hashlib
import io
import json
import subprocess
import tempfile
import time
import zlib
from pathlib import Path
import numpy as np
from PIL import Image
from interval_probe import sample
from locate import locate

def scan(path, stripe, writer, block, target):
    pts=subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-show_frames","-show_entries",
                                 "frame=best_effort_timestamp_time","-of","csv=p=0",str(path)]).decode()
    pts=[float(i.split(",")[0]) for i in pts.splitlines() if i.split(",")[0].strip()]
    y=stripe["stripe_y"]
    left=stripe["stripe_first_white_x"]
    # Refit width to decoded data, since a single integer edge may round either way.
    widths=np.arange(stripe["cell_px"]-.5,stripe["cell_px"]+.55,.05)
    coord=np.rint(left+(np.arange(42)-.5)*widths[:,None]).astype(int)
    valid=np.all((coord>=0)&(coord<960),axis=1)
    coord=coord[valid]
    cmd=["ffmpeg","-v","error","-i",str(path),"-map","0:v:0","-vf",f"format=gray,crop=960:1:0:{y}",
         "-fps_mode","passthrough","-enc_time_base","1:1000000","-f","rawvideo","-"]
    raw=subprocess.check_output(cmd)
    if len(raw)!=960*len(pts): raise ValueError("stripe count differs from PTS count")
    frames=np.frombuffer(raw,np.uint8).reshape(-1,960)
    latest=None
    last_pts=None
    hold_start=None
    hold_durations=[]
    unknown=0
    gap_s=0
    observed_s=0
    for t,row in zip(pts,frames):
        fix=None
        for coords in coord:
            values=row[coords]
            if values[0]>65 or values[1]<195 or np.any((values>70)&(values<185)): continue
            data=np.packbits(values[2:]>128).tobytes()
            if data[0]==target and data[4]==zlib.crc32(data[:4])&255:
                fix=int.from_bytes(data[1:4],"big")
                break
        writer.writerow([block,t,target if fix is not None else "",fix if fix is not None else ""])
        gap=0 if last_pts is None else t-last_pts
        if gap>.24 or latest is None or fix is None:
            gap_s+=gap
            if hold_start is not None and last_pts-hold_start>=.24:
                hold_durations.append((hold_start,last_pts))
            hold_start=None
        else:
            observed_s+=gap
            if fix==latest:
                if hold_start is None: hold_start=last_pts
            else:
                if hold_start is not None and t-hold_start>=.24: hold_durations.append((hold_start,t))
                hold_start=None
        if fix is None: unknown+=1
        latest,last_pts=fix,t
    if hold_start is not None and last_pts-hold_start>=.24: hold_durations.append((hold_start,last_pts))
    return dict(frames=len(pts),unknown_frames=unknown,unscorable_within_clip_s=round(gap_s,3),
                observed_intervals_s=round(observed_s,3),holds=hold_durations,first_pts_s=pts[0],last_pts_s=pts[-1])

def run(adb,out):
    out=out/"endurance"
    out.mkdir(exist_ok=True,parents=True)
    baseline=[]
    end=time.monotonic()+45
    a,_=sample(adb,timeout=30)
    baseline.append(a)
    while time.monotonic()<end:
        b,_=sample(adb,timeout=30)
        baseline.append(b)
        if (a["marker"] and b["marker"] and a["marker"]["channel"]==b["marker"]["channel"]
            and b["marker"]["frame"]>a["marker"]["frame"]):
            break
        a=b
        time.sleep(.15)
    else:
        (out/"not-measured.json").write_text(json.dumps({"reason":"moving target precondition unavailable","samples":baseline}))
        return
    (out/"validated-baseline.json").write_text(json.dumps(baseline,indent=2))
    target=b["marker"]["channel"]
    start=time.monotonic()
    stop=start+5400
    data=dict(target=target,start_host_s=start,requested_s=5400,blocks=[])
    with tempfile.TemporaryDirectory() as work,(out/"raw-frames.csv").open("w") as file:
        writer=csv.writer(file)
        writer.writerow(["block","capture_pts_s","channel","frame"])
        block=0
        while time.monotonic()<stop-2:
            block+=1
            secs=max(1,min(170,int(stop-time.monotonic())))
            remote="/sdcard/bench-continuous.mp4"
            before=time.monotonic()
            proc=subprocess.run(["adb","shell","screenrecord","--size","960x540","--time-limit",str(secs),remote],
                                timeout=secs+30,capture_output=True)
            after=time.monotonic()
            entry=dict(block=block,record_call_begin_s=before,record_call_end_s=after,requested_clip_s=secs)
            if proc.returncode:
                entry["capture_error"]=proc.returncode
            else:
                clip=Path(work)/"clip.mp4"
                adb("pull",remote,str(clip),timeout=100)
                # Search several decoded images for the actual marker in this recording.
                found=None
                for offset in (0,1,3,7):
                    png=subprocess.run(["ffmpeg","-loglevel","error","-ss",str(offset),"-i",str(clip),
                                        "-frames:v","1","-c:v","png","-f","image2pipe","-"],capture_output=True).stdout
                    if png: found=locate(Image.open(io.BytesIO(png)))
                    if found and found["channel"]==target: break
                if found and found["channel"]==target:
                    entry.update(scan(clip,found,writer,block,target))
                else: entry["unscorable_reason"]="target stripe absent in geometry calibration"
                entry["clip_sha256"]=hashlib.sha256(clip.read_bytes()).hexdigest()
                if block==1 or ("unscorable_reason" in entry and not (out/"incident.mp4").exists()):
                    name="first.mp4" if block==1 else "incident.mp4"
                    subprocess.run(["ffmpeg","-v","error","-y","-i",str(clip),"-t","10","-c","copy",str(out/name)],check=True)
            file.flush()
            entry["independent_screen_sample"],_=sample(adb)
            data["blocks"].append(entry)
            data["elapsed_s"]=time.monotonic()-start
            data["complete_90min"]=data["elapsed_s"]>=5398
            (out/"summary.json").write_text(json.dumps(data,indent=2))
            if proc.returncode: break
    print("endurance blocks",block,"elapsed",round(data.get("elapsed_s",0)),"target",target,flush=True)
