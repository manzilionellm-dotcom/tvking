"""Capture only numeric QA signals for one visible first-channel action."""
import json
import re
import subprocess
import time
from pathlib import Path

KEYS = {"e","ep","a","b","w","h","valid","attached","visible","session"}
PLAN = {
 1:"setUrl Android",2:"prepareCurrent Android",3:"ack envoyé vers Flutter",4:"première image Media3 reçue : a=fresh,b=horloge Media3",
 5:"firstFrame envoyé vers Flutter",6:"surface Android créée ou modifiée",7:"surface Android détruite",
 8:"dimensions média acceptées",9:"dimensions média périmées",10:"ack reçu dans le pont Dart, a=epoch reçu,b=accepté",
 11:"firstFrame reçu côté Dart, a=ack,b=accepté",12:"premier renderedFrames diffusé, a=ack,b=abonné",
 13:"écouteur du widget, a=génération,b=même instance",14:"gardes widget, a=génération,b=masque",15:"identité de chaîne jouée posée, a=génération",
 16:"composition Flutter, a=génération,b=masque"}
def clock():
 p=subprocess.run(["adb","shell","date","+%s.%3N"],capture_output=True,text=True,timeout=5,check=True)
 t=p.stdout.strip()
 if not re.fullmatch(r"\d+\.\d+",t):raise ValueError("Android numeric clock unavailable")
 return t
def capture(out,attempt,pid,anchor,host_start):
 if not pid.isdecimal():raise ValueError("Android player PID unavailable")
 p=subprocess.run(["adb","logcat","-d","-T",anchor,"--pid",pid,"-v","epoch","SevenMotionPlane:I","flutter:I","*:S"],capture_output=True,text=True,timeout=15)
 rows=[]
 for line in p.stdout.splitlines():
  if "7MPLANE " not in line:continue
  start=re.match(r"\s*(\d+\.\d+)\s",line)
  if not start:continue
  t=float(start[1])
  if t<float(anchor):continue
  fields={k:int(num) for k,num in re.findall(r"\b([a-z]+)=(-?\d+)\b",line.split("7MPLANE ",1)[1]) if k in KEYS}
  if not {"e","ep","a","b"}.issubset(fields) or fields["e"] not in PLAN:continue
  rows.append(dict(after_touch_ms=round(1000*(t-float(anchor))),reporter="android" if "SevenMotionPlane" in line.split("7MPLANE",1)[0] else "dart",**fields))
 result=dict(attempt=attempt,pid=int(pid),android_epoch_before_touch=anchor,host_before_touch=host_start,
             seconds_elapsed=round(time.monotonic()-host_start,3),logcat_returncode=p.returncode,events=rows,
             event_codes=PLAN,widget_reception_mask_bits={1:"slot possédé",2:"preuve attachée",4:"premier rendu natif",8:"audio seul",16:"audio sans vidéo"},
             build_mask_bits={1:"splash",2:"commandes visibles",4:"buffering",8:"erreur",16:"audio seul",32:"chaîne courante jouée",64:"surface Media3",128:"slot possédé",256:"lecture terminée"})
 folder=Path(out);folder.mkdir(parents=True,exist_ok=True);(folder/f"frame-plane-{attempt}.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
 return len(rows)

def instrument_harness(media):
 p=Path(media);s=p.read_text()
 def edit(s,a,b):
  if s.count(a)!=1:raise ValueError(f"expected one capture point, found {s.count(a)}")
  return s.replace(a,b)
 s=edit(s,'        start=now()\n        try:\n            if not accessibility(target,"click"):', '        from correlate_frame_plane import capture as numeric_plane, clock as android_clock\n        anchor=android_clock()\n        start=now()\n        try:\n            if not accessibility(target,"click"):')
 s=edit(s,"        finally:\n            stop.set()\n    rows=[json.loads(l) for l in dest.read_text().splitlines()]",
 """        finally:
            stop.set()
            size=numeric_plane(out,attempt,ready_pid,anchor,start)
            emit('frame-plane-evidence',attempt=attempt,numeric_events=size,apk_role='diagnostic only')
    rows=[json.loads(l) for l in dest.read_text().splitlines()]""")
 p.write_text(s)
if __name__=='__main__':
 import sys
 instrument_harness(sys.argv[1])
