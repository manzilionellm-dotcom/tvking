"""Record only our enumerated markers, numeric timestamps, flags and counters."""
import json
from pathlib import Path
import re
import subprocess
import sys

EVENTS = set("pointer overlay callback cast idle opening queued inner transition button_down button_tap attach bridge_open dart_ack dart_frame flush set_url native_set native_prepare native_queue native_ack native_frame".split())
FIELDS = set("overlay idle owns before revoked terminated playing native engaged state active generation cancelled ready closed epoch play matched media attached suspended foreground released disposing fresh".split())
ENTRY = re.compile(r'^\s*(\d+(?:\.\d+)?)\s+.*?\b(?:flutter|SMQ)\s*:\s*SMQ ([a-z_]+)((?: [a-z]+=(?:true|false|-?\d+))*)\s*$')
def extract(lines):
    for line in lines:
        match = ENTRY.fullmatch(line)
        if not match or match[2] not in EVENTS:
            continue
        values = dict(pair.split('=') for pair in match[3].split())
        if all(k in FIELDS for k in values):
            yield dict(android_epoch_s=match[1], event=match[2], **values)
if __name__ == '__main__':
    out=Path(sys.argv[1])
    pid=subprocess.check_output(['adb','shell','pidof','com.manzilionellm.tvking.lab'],timeout=8,text=True).strip()
    if not re.fullmatch(r'[0-9]+',pid):
        raise ValueError('The diagnostic process is unavailable')
    result=subprocess.run(['adb','logcat','-d','--pid',pid,'-v','epoch','-s','flutter:I','SMQ:I','*:S'],timeout=35,capture_output=True,text=True,check=True)
    rows=list(extract(result.stdout.splitlines()))
    (out/'cast-boundaries.json').write_text(json.dumps(rows,indent=2))
    print(f'Captured {len(rows)} allowlisted LAB diagnostic markers')
    if not rows: raise SystemExit(1)
