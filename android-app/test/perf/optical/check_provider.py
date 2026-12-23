"""Independently exercise public fixture HTTP endpoints and the network gate; no Android is involved."""
import argparse
import json
import subprocess
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument("out",type=Path)
p.add_argument("--count",type=int,default=5000)
p.add_argument("--cuts",type=int,nargs="*",default=[5,15,60])
a=p.parse_args()
a.out.mkdir(parents=True,exist_ok=True)
root=a.out/"provider"
args=[sys.executable,str(Path(__file__).with_name("serve.py")),"--root",str(root),"--count",str(a.count),"--channels","4"]
base="http://127.0.0.1:18223"
def fetch(path):
    with urllib.request.urlopen(base+path,timeout=2) as r:
        return r.read()
def media():
    manifest=fetch("/media/1/live.m3u8").decode()
    segment=[s for s in manifest.splitlines() if s.endswith(".ts")][-1]
    return fetch("/media/1/"+segment)
with subprocess.Popen(args) as service:
    try:
        until=time.monotonic()+45
        while True:
            try:
                raw=media()
                break
            except OSError:
                if time.monotonic()>until: raise
                time.sleep(.25)
        (a.out/"sample.ts").write_bytes(raw)
        probe=subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(a.out/"sample.ts")])
        (a.out/"segment.json").write_bytes(probe)
        m3u=fetch("/list.m3u")
        entries=json.loads(fetch("/player_api.php?username=bench&password=bench&action=get_live_streams"))
        guide=ET.fromstring(fetch("/xmltv.php"))
        assert len({line for line in m3u.splitlines() if line.startswith(b"http")})==a.count
        assert len(entries)==m3u.count(b"#EXTINF:")==len(guide.findall("channel"))==len(guide.findall("programme"))==a.count
        assert fetch("/live/bench/bench/1.m3u8").startswith(b"#EXTM3U")
        profile=dict(channels=a.count,m3u=m3u.count(b"#EXTINF:"),xtream=len(entries),guide=len(guide.findall("channel")))
        (a.out/"catalog.json").write_text(json.dumps(profile,indent=2))
        with (a.out/"network-witness.jsonl").open("w",buffering=1) as log:
            for d in a.cuts:
                req=urllib.request.Request(f"http://127.0.0.1:18224/cut/{d}",method="POST")
                with urllib.request.urlopen(req) as r: assert r.status==202
                end=time.monotonic()+d+3
                refused=restored=False
                while time.monotonic()<end:
                    t=time.monotonic_ns()
                    try:
                        data=media()
                        state="segment received"
                        restored=refused and len(data)>188
                    except OSError:
                        state="transport unavailable"
                        refused=True
                    log.write(json.dumps(dict(duration_s=d,monotonic_ns=t,state=state))+"\n")
                    if restored: break
                    time.sleep(.25)
                assert refused and restored
    finally:
        service.terminate()
