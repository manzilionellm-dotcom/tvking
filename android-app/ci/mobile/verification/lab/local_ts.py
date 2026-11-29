"""Measure a local A→B gesture from the same installed APK on two controlled transport streams."""
import json
import subprocess
import tempfile
import time
from pathlib import Path

from android_sound import AndroidSound
from cast_renderer import BASE, PORT, Renderer
from extended_ui import cast_fixture_phone, observe, home
from labui import PACKAGE, adb
from one_install import OUT, emit, stamp
from poster_probe import screen
from ui_state import wait_for_schema


def mode(database, *args):
    adb("shell", "am", "force-stop", PACKAGE)
    command = ["adb", "shell", "/data/local/tmp/seven-mutate_fixture", database, *args]
    subprocess.run(command, check=True, timeout=25)
    uid = adb("shell", "stat", "-c", "%u", database)
    if not uid.isdecimal() or int(uid) < 10000:
        raise RuntimeError("missing fixture owner")
    adb("shell", f"chown {uid}:{uid} {database}*")


def run():
    database = f"/data/user/0/{PACKAGE}/app_flutter/tv_king.db"
    wait_for_schema(database)
    adb("shell", "am", "force-stop", PACKAGE)
    subprocess.run(["adb", "shell", "/data/local/tmp/seven-seed-video", database, "2"], check=True, timeout=25)
    mode(database, "ts")
    try:
        with tempfile.TemporaryDirectory() as work, Renderer(Path(work)) as source, AndroidSound() as sound:
            source.allow_parallel_reads = True
            adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
            home()
            started = time.monotonic()
            before = cast_fixture_phone(BASE + "/catalog.m3u", False)
            emit("local-ts-A", observed=before, first_tone_ms=sound.first("A", started), signal=sound.status())
            initial_motion=before.get("previous") is not None and before.get("frame") is not None
            initial_signal=sound.routed and sound.first("A", started) is not None
            local_a=any(e["event"]=="slot-open" and e.get("letter")=="A" and e.get("actor")=="phone"
                        and e["t"]>=started for e in source.events)
            if not initial_motion and not (initial_signal and local_a):
                raise RuntimeError("A did not show motion or produce a confirmed local A tone and server opening")
            w, h = screen().size
            t = time.monotonic()
            adb("shell", "input", "swipe", str(round(w * .44)), str(round(h * .83)),
                str(round(w * .44)), str(round(h * .17)), "265")
            try:
                seen=observe("B",28)
            except TimeoutError:
                seen={}
            tone = sound.first("B", t)
            deadline = time.monotonic() + 3
            while tone is None and time.monotonic() < deadline:
                time.sleep(.10)
                tone = sound.first("B", t)
            requests = [e for e in source.events if e["t"] >= t and e["event"] == "slot-open" and e.get("actor") == "phone" and e.get("letter") == "B"]
            image = dict(ok=seen.get("previous") is not None and seen.get("frame") is not None,
                         advancing_ms=round(1000*(seen["observed_at"]-t)) if seen.get("observed_at") else None,
                         first_frame=seen.get("previous"),second_frame=seen.get("frame"),
                         first_correct_ms=round(1000*(seen["first"]-t)) if seen.get("first") else None)
            emit("one-zap",letter="B",previous="A",source="continuous MPEG-TS, 1080p H.264/AAC",
                 first_server_open_ms=round(1000*(requests[0]["t"]-t)) if requests else None,
                 baseline_A_motion=initial_motion,baseline_A_tone=initial_signal,baseline_A_net=local_a,
                 image=image,tone_ms=tone,sound_status=sound.status(),passed=bool(image["ok"] and tone is not None and sound.routed))
            (OUT/"local-ts-source.json").write_text(json.dumps(source.events))
    finally:
        mode(database, "hls")
        stamp("after-local-ts")


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        emit("local-ts-incomplete",error=type(exc).__name__,detail=str(exc)[:300])
        raise
