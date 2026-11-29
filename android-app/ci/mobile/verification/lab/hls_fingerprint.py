"""Retain only A/B fixture observations at the UI, native log, display, source and output PCM."""
import json
import os
import re
import subprocess
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
from labui import PACKAGE,adb,tree,label
from media_fixture import witness
from input_space import geometry
from one_install import emit,stamp


def identity():
    try:
        root=tree()
        flags={}
        for n in root.iter('node'):
            if n.get('package')!=PACKAGE:continue
            lab=label(n)
            ids=re.findall(r'\bLAB0{4}[01][AB]\b', lab, re.I)
            for name in ids:flags[name.upper()]=n.get('bounds')
            for word in ('EN DIRECT','LIVE','Send to a TV','Replay','REC'):
                if word.lower() in lab.lower():flags[word]=True
        meta=adb("shell","dumpsys","media_session",timeout=6)
        media=sorted(set(x.upper() for x in re.findall(r"\bLAB0{4}[01][AB]\b",meta,re.I)))
        return dict(visible=flags,android_session_labels=media)
    except Exception as exc:return dict(error=type(exc).__name__)


def trace(mark):
    try:
        data=adb("logcat","-d","-v","epoch","SevenLabCut:I","SevenMotionFeed:V","flutter:V","ExoPlayerImpl:I","NativeVideoView:V","*:S",timeout=12)
    except Exception as exc:return {"error":type(exc).__name__}
    rows=data.splitlines();start=next((i for i,line in enumerate(rows) if mark in line),None)
    if start is None:return {"marker":False}
    epoch=float(rows[start].split()[0]);res=[]
    for line in rows[start+1:]:
        try: ms=round(1000*(float(line.split()[0])-epoch))
        except (ValueError,IndexError):continue
        label_id=re.search(r"\bLAB0{4}[01][AB]\b",line,re.I)
        after=re.search(r"firstFrameAfterSwipeMs=(\d+)",line)
        kind=None
        if "promoted prepared native source" in line:kind="prepared native source promoted"
        elif after:kind="native frame after swipe"
        elif re.search(r"\bflutter\s*:",line) and re.search(r"\bzap(?:ping)?\b",line,re.I):kind="Dart log contains zap"
        elif "ExoPlayerImpl" in line and "Init " in line:kind="Media3 created"
        elif "ExoPlayerImpl" in line and "Release " in line:kind="Media3 released"
        elif label_id:kind="exact controlled channel name logged"
        if kind:res.append(dict(ms_since_log_anchor=ms,event=kind,channel=label_id[0].upper() if label_id else None,
                                native_ms=int(after[1]) if after else None))
    return dict(marker=True,events=res,clock="Android log epoch elapsed since pre-gesture marker")


def track(env,name,model,letter,interval=24,direction=1):
    display=env["display"];sound=env["sound"];server=env["fixture"]
    g=geometry();frame=display.sample();physical=frame.size
    before=identity(); baseline=witness(display.sample())
    w,h=physical if model=="host" else g["logical"]
    xy=[round(.44*w),round((.83 if direction>0 else .17)*h),round(.44*w),round((.17 if direction>0 else .83)*h)]
    lw,lh=g["logical"];valid=all((0<=x<lw and 0<=y<lh) for x,y in ((xy[0],xy[1]),(xy[2],xy[3])))
    token=uuid.uuid4().hex
    adb('shell','log','-t','SevenLabCut',token)
    stop=threading.Event();sample_ui=[]
    def poll_ui():
        stop.wait(.6)
        while not stop.is_set():
            st=time.monotonic();reading=identity();sample_ui.append(dict(ms=round(1000*(st-t0)),read_end_ms=round(1000*(time.monotonic()-t0)),**reading))
            stop.wait(2.5)
    t0=time.monotonic()
    observer=threading.Thread(target=poll_ui,daemon=True);observer.start()
    adb("shell","input","swipe",*[str(v) for v in xy],"265",timeout=10)
    dispatched=time.monotonic()
    frames=[]
    while time.monotonic()-t0<interval:
        t=time.monotonic()
        try:
            pic=display.sample();found=witness(pic)
            if not frames:pic.save(env["out"]/f"{name}-first.png")
        except Exception:found=None
        frames.append([round((time.monotonic()-t0)*1000),list(found) if found else None])
        time.sleep(.08)
    t1=time.monotonic();stop.set();observer.join(timeout=7)
    tail=identity()
    audio=[]
    for ts,val in list(sound.events.copy()):
        if t0-3<=ts<=t1 and val in ('A','B'):audio.append([round(1000*(ts-t0)),val])
    net=[]
    for e in list(server.events):
        if t0-15<=e['t']<=t1 and e['source'] in ('A','B') and not e['independent']:
            net.append(dict(at_ms=round((e['t']-t0)*1000),headers_ms=round((e['headers_sent']-t0)*1000),
                            end_ms=round((e['end']-t0)*1000),channel=e['source'],code=e['status'],method=e.get('method'),
                            type=e.get('resource'),sequence=e.get('sequence'),agent=e.get('agent'),range=e.get('range_class')))
    out=dict(test=name,expected=letter,old_or_logical=model,geometry=g,compositor_pixels=physical,coordinates=xy,within_logical=valid,
             injected_ms=round(1000*(dispatched-t0)),baseline_pixel=baseline,ui_before=before,ui_during=sample_ui,ui_after=tail,
             frames=frames,pcm=audio,pcm_status=sound.status(),first_a_tone=sound.first('A',t0),first_b_tone=sound.first('B',t0),
             source=net,native=trace(token),direction=direction)
    path=env['out']/f"gesture-{name}.json";path.write_text(json.dumps(out))
    counts=Counter(f[1][0] for f in frames if f[1]);emit("gesture-forensic",test=name,logical=valid,pixels=dict(counts),
        pcm=dict(Counter(v[1] for v in audio if v[0]>=0)),coordinates=xy,ui_after=tail)
    return frames


def exercise(env):
    # Keep the A/B variant URLs of the original reproduction intact; observe existing
    # requests, including the 15 seconds before injection that may hold prefetches.
    from input_space import geometry
    emit('geometry',**geometry())
    rows=track(env,'legacy-physical', 'host','B')
    recent=[v[1][0] for v in rows[-7:] if v[1]]
    if 'B' in recent:
        track(env,'restore-A','input','A',17,-1)
    track(env,'corrected-logical','input','B')
    stamp('after-zaps')
