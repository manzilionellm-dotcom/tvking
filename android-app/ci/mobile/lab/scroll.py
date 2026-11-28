"""Measure presented Flutter SurfaceView buffers during five identical touch traces."""
import math
import re
import statistics
import subprocess
import threading
import time

from labui import PACKAGE, adb


def measure(shelf, emit):
    size = adb("shell", "wm", "size")
    w, h = map(int, re.findall(r"(\d+)x(\d+)", size)[-1])
    layers = adb("shell", "dumpsys", "SurfaceFlinger", "--list").splitlines()
    matching = [x for x in layers if PACKAGE in x and "SurfaceView" in x]
    matching.sort(key=lambda line: ("BLAST" not in line, len(line)))
    layer = None
    for match in matching:
        result = latency(match)
        if len(result)>1 and int(result[0])>0:
            layer=match
            break
    if layer is None:
        emit("scroll-error", shelf=shelf, reason="No Flutter SurfaceView with presentation timestamps")
        return
    for trial in range(5):
        samples = set()
        periods = []
        stop = threading.Event()

        def collect():
            while not stop.is_set():
                lines=latency(layer)
                if lines and lines[0].isdigit():
                    periods.append(int(lines[0]))
                    for line in lines[1:]:
                        fields = line.split()
                        if len(fields)==3 and fields[1].isdigit():
                            stamp = int(fields[1])
                            if 0 < stamp < 2**63-1:
                                samples.add(stamp)
                stop.wait(.45)

        # Bound samples by guest uptime on the same clock as SurfaceFlinger.
        def guest_ns():
            return int(float(adb("shell","cat","/proc/uptime").split()[0])*1e9)
        start_ns=guest_ns()
        thread=threading.Thread(target=collect,daemon=True)
        thread.start()
        start=time.monotonic()
        gesture=0
        while time.monotonic()-start<60:
            y1,y2=(.75,.28) if (gesture//4)%2==0 else (.28,.75)
            adb("shell","input","swipe",str(w//2),str(round(h*y1)),str(w//2),str(round(h*y2)),"450")
            gesture+=1
        end_ns=guest_ns()
        stop.set()
        thread.join(timeout=5)
        frames=sorted(x for x in samples if start_ns<=x<=end_ns)
        periods=[p for p in periods if p>0]
        intervals=sorted((b-a)/1e6 for a,b in zip(frames,frames[1:]))
        if not intervals or not periods:
            emit("scroll-error",shelf=shelf,trial=trial+1,reason="No presented buffers recovered")
            continue
        period_ms=statistics.median(periods)/1e6
        emit("scroll",shelf=shelf,trial=trial+1,gestures=gesture,seconds=round(time.monotonic()-start,2),
             refresh_hz=round(1000/period_ms,2),sampled_buffers=len(frames),
             presentation_p50_ms=round(statistics.median(intervals),2),
             presentation_p95_ms=round(intervals[math.ceil(.95*len(intervals))-1],2),
             longest_gap_ms=round(max(intervals),2),gaps_over_1_5_refresh=sum(x>1.5*period_ms for x in intervals))


def latency(layer):
    # Le nom de couche contient souvent des parenthèses. Le passer comme
    # argument shell protégé évite leur interprétation par le shell Android.
    import shlex
    return adb("shell","dumpsys SurfaceFlinger --latency "+shlex.quote(layer)).splitlines()
