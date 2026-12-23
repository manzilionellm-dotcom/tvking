"""Read-only MediaCodec and app timing evidence from the disposable guest. Output has no request paths."""
import json
import os
import re
import subprocess
from pathlib import Path

def shell(*args):
    return subprocess.run(['adb',*args],capture_output=True,timeout=45).stdout.decode(errors='replace')
pkg='com.sevenmotion.tv.seven_tv'
if shell('shell','getprop','ro.kernel.qemu').strip()!='1': raise RuntimeError('disposable guest required')
# A fresh PID may replace the first after startup, so retain only the last confirmed app's log.
pid=shell('shell','pidof',pkg).strip().split()
log=shell('logcat','-d','-v','monotonic','--pid',pid[0]) if pid else ''
events=[]
for line in log.splitlines():
    m=re.match(r'\s*(\d+\.\d+)\s+.*?\b(ExoPlayerImpl|MediaCodec|CCodec|ACodec|MediaCodecVideoRenderer|SurfaceUtils)\s*:',line)
    if not m:continue
    for name,p in [('player_init',r'\bInit\b'),('player_release',r'\bRelease\b'),('decoder_allocate',r'allocate\('),
                   ('decoder_configured',r'setup formats|configureOutputBuffers|output format changed'),
                   ('surface_connect',r'connecting to surface|connectToSurface'),('surface_disconnect',r'disconnecting from surface')]:
        if re.search(p,line,re.I):
            events.append(dict(guest_monotonic_s=float(m[1]),tag=m[2],event=name))
            break
bbox=shell('shell','cat','/data/user/0/'+pkg+'/files/blackbox.log')
observations=[]
for line in bbox.splitlines():
    match=re.match(r'^(\d{2}/\d{2}) (\d{2}:\d{2}:\d{2}) [A-Z] \[([A-Z0-9_]+)\] (.*)',line)
    if not match:continue
    text=match[4]
    for event,pattern in [('zap_number',r'zap\s*:\s*n°(\d+)'),('decoder_known',r'décodeur ([a-z0-9._-]{2,90})'),
                          ('source_dimensions',r'\b(\d{3,4}\s*[x×]\s*\d{3,4})\b')]:
        v=re.search(pattern,text,re.I)
        if v:observations.append(dict(guest_wall_day=match[1],guest_wall_hms=match[2],tag=match[3],event=event,value=v[1]))
evidence=Path(os.environ['BENCH_EVIDENCE'])
(evidence/'native-timeline.json').write_text(json.dumps(dict(process_observed=bool(pid),codec_events=events,blackbox_observations=observations),indent=2))
