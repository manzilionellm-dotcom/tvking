"""Locate and export visible source frames across previews, full screen and letterboxing."""
import argparse
import csv
import subprocess
from pathlib import Path
from PIL import Image
from locate import locate

def track(source,output):
    # Preserve presentation timestamps even if Android skipped frames.
    frames=["ffprobe","-v","error","-select_streams","v:0","-show_frames","-show_entries",
            "frame=best_effort_timestamp_time","-of","csv=p=0",str(source)]
    cmd=["ffmpeg","-v","error","-i",str(source),"-map","0:v:0","-vf","scale=960:540",
         "-pix_fmt","gray","-vsync","0","-f","rawvideo","-"]
    with subprocess.Popen(frames,stdout=subprocess.PIPE,text=True) as pts, subprocess.Popen(cmd,stdout=subprocess.PIPE) as dec, output.open("w") as file:
        w=csv.writer(file)
        w.writerow(["capture_pts_s","channel","frame","stripe_y","stripe_first_white_x","cell_px"])
        for line in pts.stdout:
            field=line.strip().split(",")[0]
            if not field: continue
            raw=dec.stdout.read(960*540)
            if len(raw)!=960*540: raise ValueError("short decoded frame")
            fix=locate(Image.frombytes("L",(960,540),raw))
            w.writerow([float(field),*(fix.values() if fix else [""]*5)])
        if dec.stdout.read(1) or dec.wait() or pts.wait(): raise RuntimeError("decoder timestamps mismatch")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("capture",type=Path)
    p.add_argument("csv",type=Path)
    a=p.parse_args()
    track(a.capture,a.csv)
