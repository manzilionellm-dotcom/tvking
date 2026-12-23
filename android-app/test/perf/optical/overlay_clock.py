"""Recover frame presentation time when the small Android overlay loses its final OCR digits."""
import io
import math
import re
import statistics
import subprocess
from PIL import Image,ImageOps

def read_clock(clip,rows,press_s):
    # The helper and the overlay both use CLOCK_MONOTONIC, in nanoseconds.
    integer_digits=len(str(int(press_s)))
    anchors=[]
    for i in sorted({round(k*(len(rows)-2)/12)+1 for k in range(12)}):
        shot=subprocess.run(["ffmpeg","-v","error","-threads","1","-i",str(clip),"-vf",f"select=eq(n\\,{i})",
                             "-frames:v","1","-threads","1","-f","image2pipe","-c:v","png","-"],capture_output=True,check=True)
        im=Image.open(io.BytesIO(shot.stdout));tip=im.crop((0,0,290,27)).convert("L").resize((1160,108),Image.Resampling.LANCZOS)
        buf=io.BytesIO();ImageOps.invert(tip.point(lambda v:255 if v>194 else 0)).save(buf,format="PNG")
        words=subprocess.run(["tesseract","stdin","stdout","--psm","7"],input=buf.getvalue(),capture_output=True).stdout.decode(errors="replace").strip()
        token=re.sub(r"\s","",words)
        match=re.match(r"(\d+)",token)
        frame=re.search(r"[fF]=(\d+)\((\d+)\)",token)
        if not (match and frame and int(frame[1])-int(frame[2])==i+1 and len(match[1])>=integer_digits+4):continue
        guest=int(match[1][:integer_digits+4])/10000
        pts=float(rows[i]["capture_pts_s"])
        if abs(guest-press_s)>35:continue
        anchors.append(dict(frame=i,guest_frame_s=guest,pts_s=pts,offset_s=guest-pts,ocr=words))
    if len(anchors)<4:return None,anchors
    midpoint=statistics.median(r["offset_s"] for r in anchors)
    used=[r for r in anchors if abs(r["offset_s"]-midpoint)<.001]
    if len(used)<4 or used[-1]["pts_s"]-used[0]["pts_s"]<5:return None,anchors
    return (min(r["offset_s"] for r in used)-.002,max(r["offset_s"] for r in used)+.0021),anchors
