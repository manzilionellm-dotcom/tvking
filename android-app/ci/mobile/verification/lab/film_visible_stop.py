"""Identify the film remote by both foreground glyphs in the final emulator composition."""
from collections import deque
import re
import tempfile
import time
from xml.etree.ElementTree import Element

from PIL import Image

def glyph_pairs(frame):
    width, height = frame.size
    sw = 360
    small = frame.convert("RGB").resize((sw, round(height * sw / width)), Image.Resampling.BILINEAR)
    sh = small.height
    left, top, right, bottom = round(sw * .15), round(sh * .3), round(sw * .86), round(sh * .82)
    pixels = small.load()
    whites = {(x,y) for y in range(top,bottom) for x in range(left,right)
              if min(pixels[x,y]) >= 200 and max(pixels[x,y])-min(pixels[x,y]) < 38}
    parts = []
    while whites:
        p = whites.pop()
        queue = deque([p]); coords = [p]
        while queue:
            x,y = queue.popleft()
            for near in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if near in whites:
                    whites.remove(near); queue.append(near); coords.append(near)
        xs,ys = zip(*coords)
        x0,y0,x1,y1 = min(xs),min(ys),max(xs)+1,max(ys)+1
        w,h = x1-x0,y1-y0
        if 3 <= w <= 35 and 9 <= h <= 38 and len(coords) / (w*h) > .77:
            parts.append(((x0+x1)/2,(y0+y1)/2,w,h,len(coords)/(w*h)))
    out = []
    for sx,sy,w,h,fill in parts:
        if not (.86 <= w/h <= 1.14 and w >= 10 and fill >= .86):
            continue
        bars = sorted((x,y,bw,bh) for x,y,bw,bh,_ in parts
            if .16 <= bw/bh <= .57 and .72*h <= bh <= 1.36*h and
            abs(y-sy) <= .18*h and .09*sw < sx-x < .31*sw)
        for a,b in zip(bars,bars[1:]):
            if .5*w < b[0]-a[0] < 1.22*w and abs(a[2]-b[2])<=2 and abs(a[3]-b[3])<=2:
                out.append(dict(stop=[round(sx*width/sw),round(sy*height/sh)],
                    pause=[round((a[0]+b[0])*width/(2*sw)),round((a[1]+b[1])*height/(2*sh))],
                    white_fill=round(fill,3),stop_icon_px=[round(w*width/sw),round(h*height/sh)]))
    return out

def foreground_evidence():
    from labui import PACKAGE, adb
    window = adb("shell","dumpsys","window",timeout=10)
    activity = adb("shell","dumpsys","activity","activities",timeout=10)
    values = {}
    for src,keys in [(window,("mCurrentFocus","mFocusedApp")),(activity,("topResumedActivity","mResumedActivity","ResumedActivity:"))]:
        for key in keys:
            lines = [line for line in src.splitlines() if key in line]
            if lines: values[key] = any(PACKAGE + "/" in line for line in lines)
    return values

def visible(apk, log, limit=28, require_node=False):
    from labui import PACKAGE, tree, label
    from input_space import geometry
    from phone_cast_return import display
    from remote_controls import masks, score
    refs = masks(apk)
    until = time.monotonic()+limit
    previous_pair=None
    with tempfile.TemporaryDirectory() as folder:
        while time.monotonic()<until:
            ns = [n for n in tree().iter("node") if n.get("package")==PACKAGE]
            if not any("streaming to" in label(n).lower() or "playback continues" in label(n).lower() for n in ns):
                time.sleep(.15); continue
            focused = foreground_evidence()
            if not any(focused.values()):
                time.sleep(.15); continue
            frame = display(folder)
            pairs = glyph_pairs(frame)
            if len(pairs)!=1:
                time.sleep(.15); continue
            pair = pairs[0]
            x,y = pair['stop']
            lx,ly = geometry()['logical']; w,h = frame.size
            target_px = (round(x*lx/w),round(y*ly/h))
            candidates = []
            for n in ns:
                r = tuple(map(int,re.findall(r"-?\d+",n.get("bounds",""))))
                if len(r)!=4 or n.get('clickable')!='true' or n.get('class')!='android.view.View': continue
                a,b,c,d=r
                if (a<=target_px[0]<c and b<=target_px[1]<d and .07*lx<c-a<.23*lx
                        and .84<(c-a)/max(1,d-b)<1.2 and abs((a+c)/2-target_px[0])<.12*(c-a)
                        and abs((b+d)/2-target_px[1])<.12*(d-b)):
                    candidates.append((r,n))
            if candidates:
                r,node = min(candidates,key=lambda it:(it[0][2]-it[0][0])*(it[0][3]-it[0][1]))
                node_seen=True
            else:
                if require_node or previous_pair != pair:
                    previous_pair=pair; time.sleep(.15); continue
                # Two successive display captures agree. A physical tap does not depend
                # on whether accessibility has already switched from the underlying controls.
                half=pair['stop_icon_px'][0]*1.75
                r=(round((x-half)*lx/w),round((y-half)*ly/h),round((x+half)*lx/w),round((y+half)*ly/h))
                node=Element('node',{'bounds':f'[{r[0]},{r[1]}][{r[2]},{r[3]}]','package':PACKAGE})
                node_seen=False
            box = (round(r[0]*w/lx),round(r[1]*h/ly),round(r[2]*w/lx),round(r[3]*h/ly))
            overlap = score(frame,box,refs).get('stop',0)
            if overlap < .85: continue
            log("film-foreground-pair",**pair,stop_signed_iou=round(overlap,3),focus_indicators=focused,
                exact_android_node=node_seen,control_bounds=list(r),raw_input=list(target_px),logical=[lx,ly],display=[w,h])
            return node
    raise RuntimeError("Cannot simultaneously establish a foreground Pause/Stop pair, app focus and exact visible Stop node")
