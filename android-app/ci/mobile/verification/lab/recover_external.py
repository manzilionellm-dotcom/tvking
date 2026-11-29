"""Acknowledge only named Android platform ANRs that put a real modal in front of this test."""
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from android_dialog import named_not_responding
from poster_probe import screen

dest = Path(sys.argv[1])
count = 0
while count < 5:
    time.sleep(4)
    try:
        focus = subprocess.run(["adb", "shell", "dumpsys", "window", "windows"], capture_output=True,
                               text=True, timeout=7).stdout
        if not any(re.search(r"(mCurrentFocus|mFocusedWindow).*Application (Not Responding|Error)", line, re.I)
                   for line in focus.splitlines()):
            continue
        image = screen()
        match = named_not_responding(image)
        if not match:
            continue
        app, (x, y) = match
        image.save(dest / f"named-system-dialog-{count}.png")
        subprocess.run(["adb", "shell", "input", "tap", str(x), str(y)], check=True, timeout=7)
        with (dest / "external-system-ui.jsonl").open("a") as out:
            out.write(json.dumps({"stage":"named-platform-anr","title":app,"action":"Close app",
                                 "t":time.monotonic()}) + "\n")
        count += 1
        time.sleep(4)
    except (OSError, ValueError, subprocess.SubprocessError):
        continue
