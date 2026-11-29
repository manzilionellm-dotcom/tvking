"""Collect just numeric diagnostics for the two PixelCopy targets and the synthetic emulator layers."""
import hashlib
import json
import re
import subprocess
import threading
import time
from pathlib import Path

ALLOWED=set('e ep serial sid control oid samesurface valid ctrvalid width height sx sy wx wy left top right bottom rectvisible viewid parentid viewalpha viewz tx ty hold rendered dropped skipped metadata mode status marker dark w h rank parentw parenth'.split())
def logs(folder,attempt,pid,anchor):
    args=['adb','logcat','-d','-T',anchor,'--pid',pid,'-v','epoch','SevenMotionPlane:I','*:S']
    p=subprocess.run(args,capture_output=True,text=True,timeout=18)
    rows=[]
    for line in p.stdout.splitlines():
        if '7MPIX ' not in line:continue
        tm=re.match(r'\s*(\d+\.\d+)\s',line)
        if not tm or float(tm[1])<float(anchor):continue
        data={key:int(value) for key,value in re.findall(r'\b([a-z]+)=(-?\d+)\b',line.split('7MPIX ',1)[1]) if key in ALLOWED}
        if not {'e','ep','serial'}<=data.keys():continue
        rows.append(dict(after_touch_ms=round(1000*(float(tm[1])-float(anchor))),**data))
    Path(folder,f'pixelcopy-{attempt}.json').write_text(json.dumps({'attempt':attempt,'returncode':p.returncode,'events':rows,'modes':{1:'SurfaceView Media3',2:'fenêtre de l’activité, sans garantie d’inclusion des surfaces enfants'},'marker':'0–255 canal A, 256–511 canal B, -1 non classable','dark':'pour mille des pixels centraux où toutes les composantes <16'},ensure_ascii=False,indent=2))
def sf_capture(folder,attempt,start):
    def shell(*a,timeout=5):
        p=subprocess.run(['adb','shell','dumpsys','SurfaceFlinger',*a],capture_output=True,text=True,timeout=timeout)
        return p.stdout
    out=[]
    for trigger in (4,10,18,30):
        time.sleep(max(0,start+trigger-time.monotonic()))
        try:
            layers=[x.strip() for x in shell('--list').splitlines() if 'com.manzilionellm.tvking.lab' in x][:32]
            raw=shell(timeout=10)
            item={'elapsed_s':round(time.monotonic()-start,3),'layers':[]}
            for ordinal,name in enumerate(layers):
                role=next((k for k in ('FlutterSurfaceView','SurfaceView','BLAST','ActivityRecord','InputSink','Snapshot') if k in name),'window')
                ids=[int(v) for v in re.findall(r'#(\d+)',name)]
                latency=[]
                if 'SurfaceView' in name or 'BLAST' in name:
                    rows=shell('--latency',name).splitlines()
                    for line in rows:
                        if re.fullmatch(r'\s*\d+\s+\d+\s+\d+\s*',line):
                            t=list(map(int,line.split()))
                            if min(t)>0 and max(t)<2**63-1:latency.append(t)
                parsed=[]
                for line in raw.splitlines():
                    if name not in line:continue
                    signals={k:[int(v) for v in re.findall(r'-?\d+',field)][:6] for k,field in re.findall(r'\b(parent|z|layerStack|bounds|crop|frameNumber|layerId)\s*[=:]\s*(\[[^\]]+\]|-?\d+)',line)}
                    if signals:parsed.append(signals)
                item['layers'].append(dict(list_order=ordinal,role=role,ids=ids,identity=hashlib.sha256(name.encode()).hexdigest()[:14],frames_in_history=len(latency),last_present_ns=latency[-1][1] if latency else None,geometry_from_text=parsed[:12]))
            out.append(item)
        except (OSError,subprocess.SubprocessError) as exc:out.append({'trigger':trigger,'error':type(exc).__name__})
    Path(folder,f'compositor-{attempt}.json').write_text(json.dumps(out,indent=2))
def inject(path):
    p=Path(path);s=p.read_text()
    old='        start=now()\n        try:\n            if not accessibility(target,"click"):'
    new='        start=now()\n        from pixel_harness import sf_capture,logs as pixel_logs\n        layers=threading.Thread(target=sf_capture,args=(out,attempt,start),daemon=True);layers.start()\n        try:\n            if not accessibility(target,"click"):'
    assert s.count(old)==1;s=s.replace(old,new)
    old='            stop.set()\n            source_probe.join(14);console_probe.join(10)'
    new='            time.sleep(max(0,start+42-now()))\n'+old
    assert s.count(old)==1;s=s.replace(old,new)
    old='            size=numeric_plane(out,attempt,ready_pid,anchor,start)'
    new=old+'\n            pixel_logs(out,attempt,ready_pid,anchor)\n            layers.join(timeout=25)'
    assert s.count(old)==1;p.write_text(s.replace(old,new))
if __name__=='__main__':
    import sys
    inject(sys.argv[1])
