"""Repeat only a previously unconfirmed on-phone gesture before handing A to the renderer."""
import json
import subprocess
import time
from one_install import OUT, emit
from android_sound import AndroidSound
from extended_ui import observe, home
from labui import adb
from poster_probe import screen


def verify(renderer, phone, open_a):
    rows = [json.loads(s) for s in (OUT/"one-install.jsonl").read_text().splitlines() if s]
    if any(v.get("stage")=="one-zap" and v.get("letter")=="B" and v.get("passed") for v in rows):
        return phone
    if len(phone)!=2 or None in phone:
        return phone
    try:
        with AndroidSound() as sound:
            w,h=screen().size
            t=time.monotonic()
            adb("shell","input","swipe",str(round(w*.44)),str(round(h*.83)),
                str(round(w*.44)),str(round(h*.17)),"265")
            try: seen=observe("B",28)
            except TimeoutError: seen={}
            tone=sound.first("B",t)
            limit=time.monotonic()+3
            while tone is None and time.monotonic()<limit:
                time.sleep(.1); tone=sound.first("B",t)
            opened=next((e for e in renderer.events if e["event"]=="slot-open" and e.get("letter")=="B" and
                         e.get("actor")=="phone" and e["t"]>=t),None)
            image=dict(ok=seen.get("previous") is not None and seen.get("frame") is not None,
                       first_frame=seen.get("previous"),second_frame=seen.get("frame"),
                       first_correct_ms=round(1000*(seen["first"]-t)) if seen.get("first") else None,
                       advancing_ms=round(1000*(seen["observed_at"]-t)) if seen.get("observed_at") else None)
            emit("one-zap",source="continuous MPEG-TS, pre-Cast after recording",previous="A",letter="B",
                 baseline_A_motion=True,baseline_A_frames=phone,image=image,tone_ms=tone,sound_status=sound.status(),
                 first_server_open_ms=round(1000*(opened["t"]-t)) if opened else None,
                 passed=bool(image["ok"] and tone is not None and sound.routed))
    except (RuntimeError,TimeoutError,OSError,ValueError,subprocess.SubprocessError) as exc:
        emit("pre-cast-zap-incomplete",error=type(exc).__name__)
    home()
    return open_a(False)
