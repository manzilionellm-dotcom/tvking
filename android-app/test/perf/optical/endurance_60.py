"""One hour of controlled playback. Do not select or restart a channel after qualifying it."""
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from handset_probe import begin, moving, out, score_output_audio, source_age
from avd_smoke import adb
from endurance import run

def pid():
    proc = subprocess.run(["adb", "shell", "pidof", os.environ["BENCH_PACKAGE"]], capture_output=True, timeout=8)
    return proc.stdout.decode().strip()

def monitors(stop, start, pids, audio):
    slots = [15, 1200, 2400, 3520]
    while not stop.is_set():
        elapsed = time.monotonic() - start
        try:
            pids.append({"elapsed_s": round(elapsed, 2), "pid": pid()})
        except subprocess.SubprocessError as error:
            pids.append({"elapsed_s": round(elapsed, 2), "capture_error": type(error).__name__})
        if slots and elapsed >= slots[0]:
            scheduled = slots.pop(0)
            try:
                probe = score_output_audio(1)
                for name in ("guest-audio.flac", "audio-record.txt"):
                    src = out / name
                    if src.exists():
                        shutil.move(src, out / f"{scheduled}-{name}")
            except (subprocess.SubprocessError, OSError, ValueError) as error:
                probe = {"status": "invalid_capture", "reason": str(error)[:160]}
            audio.append({"elapsed_s": round(elapsed, 2), **probe})
        (out / "process-audio.json").write_text(json.dumps({"pids": pids, "audio": audio}))
        stop.wait(10)

begin()
initial, _, _ = moving(1, 25)
if not initial:
    raise RuntimeError("CH01 initial movement unconfirmed")
initial_pid = pid()
start = time.monotonic()
stop = threading.Event()
pids, audio = [], []
monitor = threading.Thread(target=monitors, args=(stop, start, pids, audio), daemon=True)
monitor.start()
try:
    run(adb, out)
finally:
    stop.set()
    monitor.join(55)
s = json.loads((out / "endurance" / "summary.json").read_text())
remaining = s["start_host_s"] + 3600 - time.monotonic()
if 0 < remaining < 8:
    time.sleep(remaining)
final, _, _ = moving(1, 25, after_frame=initial[-1]["marker"]["frame"])
elapsed = time.monotonic() - s["start_host_s"]
covered = sum(b.get("observed_intervals_s", 0) for b in s["blocks"])
holds = [(t, u) for b in s["blocks"] for t, u in b.get("holds", [])]
crashes = subprocess.run(["adb", "logcat", "-b", "crash", "-d"], capture_output=True, text=True, timeout=15).stdout
(out / "crash-buffer.txt").write_text(crashes)
report = {"apk_sha256": os.environ["APK_SHA256"], "package": os.environ["BENCH_PACKAGE"],
          "elapsed_s": round(elapsed, 3), "covered_s": round(covered, 3),
          "coverage_percent": round(100 * covered / elapsed, 2), "observed_holds_ge_240ms": len(holds),
          "observed_lost_s": round(sum(u - t - .04 for t, u in holds), 3),
          "first": initial[-1], "last": final[-1] if final else None,
          "last_frame_age_s": source_age(final[-1]) if final else None,
          "pid_at_start": initial_pid, "pid_at_end": pid(), "observed_pids": sorted({x.get("pid", "") for x in pids}),
          "crash_buffer_mentions_package": os.environ["BENCH_PACKAGE"] in crashes, "audio": audio,
          "scored_blocks": sum("observed_intervals_s" in b for b in s["blocks"]), "total_blocks": len(s["blocks"])}
(out / "hour-result.json").write_text(json.dumps(report, indent=2))
print(json.dumps(report), flush=True)
if elapsed < 3598 or not final or covered <= 0:
    raise RuntimeError("endurance incomplete or unqualified")
