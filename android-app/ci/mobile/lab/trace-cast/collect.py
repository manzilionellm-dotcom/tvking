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
def collect(out):
    out = Path(out)
    anchor = out / "post-touch-native-events.json"
    if anchor.exists():
        pid = str(json.loads(anchor.read_text())["pid"])
    else:
        result = subprocess.run(["adb","shell","pidof","com.manzilionellm.tvking.lab"],capture_output=True,text=True,timeout=8)
        pid = result.stdout.strip()
    cmd = ["adb","logcat","-d","-v","epoch"]
    if re.fullmatch(r"[0-9]+",pid):
        cmd += ["--pid",pid]
    cmd += ["-s","flutter:I","SMQ:I","*:S"]
    result=subprocess.run(cmd,timeout=35,capture_output=True,text=True,check=True)
    rows=list(extract(result.stdout.splitlines()))
    dest=out/"cast-boundaries.json"
    if rows or not dest.exists():
        dest.write_text(json.dumps(rows,indent=2))
    print(f"Captured {len(rows)} allowlisted LAB diagnostic markers")
    return bool(rows)
if __name__ == "__main__":
    raise SystemExit(0 if collect(sys.argv[1]) else 1)
