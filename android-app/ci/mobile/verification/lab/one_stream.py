"""Keep the live MPEG-TS selected as A or B while pressing the displayed REC control."""
import re
import subprocess
import time
from unittest.mock import patch
from cast_renderer import BASE, PORT, Renderer
from extended_ui import cast_fixture_phone, observe, home
from labui import PACKAGE, adb
from one_install import emit,stamp
from poster_probe import screen
from recording_probe import marked_clip
from ui_state import wait_for_schema


class Source(Renderer):
    def __enter__(self):
        self.allow_parallel_reads = True
        adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        with patch("cast_renderer.make_clip", marked_clip):
            return super().__enter__()


def open_zap_then_stay(env):
    source=env["fixture"]; sound=env["sound"]
    db=f"/data/user/0/{PACKAGE}/app_flutter/tv_king.db"
    wait_for_schema(db)
    adb("shell","am","force-stop",PACKAGE)
    subprocess.run(["adb","shell","/data/local/tmp/seven-seed-video",db,"2"],check=True,timeout=20)
    subprocess.run(["adb","shell","/data/local/tmp/seven-mutate_fixture",db,"ts"],check=True,timeout=20)
    uid=adb("shell","stat","-c","%u",db)
    if not uid.isdecimal() or int(uid)<10000:raise RuntimeError("unexpected fixture owner")
    adb("shell",f"chown {uid}:{uid} {db}*")
    home()
    t0=time.monotonic()
    try: before=cast_fixture_phone(BASE+"/catalog.m3u",False)
    except (TimeoutError,OSError,subprocess.SubprocessError): before={}
    has_motion=before.get("previous") is not None and before.get("frame") is not None
    tone_a=sound.first("A",t0)
    net_a=any(e["event"]=="slot-open" and e.get("letter")=="A" and e.get("actor")=="phone" and e["t"]>=t0 for e in source.events)
    emit("local-ts-A",observed=before,first_tone_ms=tone_a,signal=sound.status(),accepted_A=net_a)
    if not has_motion and not(net_a and tone_a is not None and sound.routed):
        emit("zap-precondition-unavailable",channel="A")
        return
    w,h=screen().size
    t=time.monotonic()
    adb("shell","input","swipe",str(round(w*.44)),str(round(h*.83)),str(round(w*.44)),str(round(h*.17)),"265")
    try: seen=observe("B",30)
    except (TimeoutError,OSError,subprocess.SubprocessError): seen={}
    tone=sound.first("B",t)
    until=time.monotonic()+3
    while tone is None and time.monotonic()<until:
        time.sleep(.1);tone=sound.first("B",t)
    req=[e for e in source.events if e["event"]=="slot-open" and e.get("actor")=="phone" and e.get("letter")=="B"]
    image=dict(ok=seen.get("previous") is not None and seen.get("frame") is not None,first_frame=seen.get("previous"),second_frame=seen.get("frame"),first_correct_ms=round(1000*(seen["first"]-t)) if seen.get("first") else None,advancing_ms=round(1000*(seen["observed_at"]-t)) if seen.get("observed_at") else None)
    emit("one-zap",source="same 1080p MPEG-TS immediately before REC",letter="B",previous="A",image=image,tone_ms=tone,sound_status=sound.status(),baseline_A_motion=has_motion,baseline_A_tone_ms=tone_a,first_new_B_server_ms=next((round(1000*(e["t"]-t)) for e in req if e["t"]>=t),None),prior_B_requests=sum(e["t"]<t for e in req),passed=bool(image["ok"] and tone is not None and sound.routed))
    stamp("after-zaps")
