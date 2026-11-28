"""Explicit Cast to a loopback-confined software DLNA renderer, on the installed LAB APK."""
from installed_apk import installed_digest
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image
from cast_renderer import BASE, PORT, Renderer
from labui import fields, enter, postpone_optimizer, PACKAGE, adb, isolate_app, launch, locate, press, tap, tree
from extended_ui import cast_fixture_phone, observe
from media_fixture import witness
from labui import permit_cellular
from screen_audit import snapshot

apk,out = map(Path,sys.argv[1:])
lab=Path(__file__).resolve().parent
events=out/"dlna-device.jsonl"
now=time.monotonic


def emit(stage,**kw):
    with events.open("a") as f: f.write(json.dumps(dict(stage=stage,time=now(),**kw))+"\n")


def capture():
    return subprocess.check_output(["adb","exec-out","screencap","-p"],timeout=15)


def dims():
    return Image.open(io.BytesIO(capture())).size


def scroll_portion(a,b):
    w,h=dims()
    adb("shell","input","swipe",str(w//2),str(int(h*a)),str(w//2),str(int(h*b)),"200")


def reveal(pattern):
    try: return locate(pattern,2)
    except TimeoutError:
        w,h=dims()
        adb("shell","input","tap",str(int(w*.47)),str(int(h*.54)))
        return locate(pattern,5)


def find_group(pattern):
    for i in range(9):
        postpone_optimizer()
        try: return locate(pattern,2)
        except TimeoutError:
            if i==8: raise
            scroll_portion(.8,.35)


def optical(channel,timeout=20):
    observed=observe(channel, timeout)
    return [observed["previous"], observed["frame"]]



def network_uid():
    return re.search(r" uid:(\d+)",adb("shell","cmd","package","list","packages","-U",PACKAGE))[1]


def source_and_phone():
    adb("install","-r",str(apk),timeout=120)
    adb("shell","pm","clear",PACKAGE); isolate_app()
    adb("shell","pm","set-permission-flags",PACKAGE,"android.permission.POST_NOTIFICATIONS","user-set","user-fixed")
    expected=hashlib.sha256(apk.read_bytes()).hexdigest()

    assert installed_digest(PACKAGE)==expected
    emit("installed",sha256=expected)
    launch()
    frame=cast_fixture_phone(BASE+"/catalog.m3u")
    emit("phone-before-picker",frames=[frame["previous"], frame["frame"]],receiver="no software renderer advertised")



def cast_button():
    tap(reveal(r"Send to a TV|Casting.*manage|Envoyer.*télé|Diffusion.*gérer"))


def receiver_image(mark,t):
    while now()-t<45:
        observed=[e for e in renderer.events if e["event"]=="receiver-frame" and e["t"]>t and e["letter"]==mark]
        if observed:
            emit("software-receiver",expected=mark,touch_to_advancing_frames_ms=round(1000*(observed[0]["t"]-t)),
                 frame=observed[0]["frame"])
            return
        time.sleep(.1)
    raise TimeoutError("FFmpeg receiver did not decode the requested channel")


def select_and_cast(mark):
    cast_button()
    try:tile=locate(r"7 MOTION LAB Renderer",8)
    except TimeoutError:
        press(r"^(Refresh|Actualiser)$",6);tile=locate(r"7 MOTION LAB Renderer",20)
    t=now(); tap(tile)
    receiver_image(mark,t)


def stop_cast():
    cast_button(); press(r"^Stop$|Stop casting|Arrêter",10)
    time.sleep(.5)


fixtures = None
with tempfile.TemporaryDirectory() as tmp,Renderer(Path(tmp)) as renderer:
    redirect=[]
    responder=None; ad=None
    try:
        adb("reverse",f"tcp:{PORT}",f"tcp:{PORT}")
        source_and_phone()
        cast_button()
        from labui import label
        try:
            msg=locate(r"No receiver|Aucun récepteur",18)
            emit("no-receiver",vpn_guidance="vpn" in label(msg).lower(),confirmed_vpn_tunnel=False)
        except TimeoutError:
            emit("no-receiver",vpn_guidance=False,not_observed=True,ui=snapshot())
        adb("shell","input","keyevent","KEYCODE_BACK")
        emit("dismiss-no-receiver",phone_frames=optical("A"))
        binary=Path(tmp)/"sevenlab-ssdp"
        subprocess.run(["cc","-O2","-s","-static",str(lab/"receiver-ssdp.c"),"-o",str(binary)],check=True)
        adb("push",str(binary),"/data/local/tmp/sevenlab-ssdp")
        adb("shell","chmod","755","/data/local/tmp/sevenlab-ssdp")
        # Only the tested app's own fixture discovery datagrams are redirected to the loopback responder.
        redirect=["OUTPUT","-p","udp","-d","239.255.255.250","--dport","1900","-m","owner",
                  "--uid-owner",network_uid(),"-j","DNAT","--to-destination","127.0.0.1:18750"]
        responder=subprocess.Popen(["adb","shell","/data/local/tmp/sevenlab-ssdp"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        adb("shell","iptables","-t","nat","-I",*redirect)
        from receiver_ad import Ad
        ad=Ad(lab,tmp,"127.0.0.1");ad.start()
        emit("discovery-fixture",mode="test-only local unicast advertisement; subsequent device XML, SOAP and decoder are genuine")
        select_and_cast("A")
        before=now(); scroll_portion(.8,.23); receiver_image("B",before)
        stop_cast()
        try:
            tap(reveal(r"^Play$|^Lecture$|^Lire$"))
            emit("phone-resume",phone_frames=optical("B"))
        except TimeoutError:
            emit("phone-resume",phone_frames=None)
        adb("shell","am","force-stop",PACKAGE); launch()
        tap(find_group(r"^Movies$|^Films$"))
        tap(find_group(r"LABMOVIE"))
        try: tap(locate(r"^Play$|^Watch$|^Lire$|^Regarder$",6))
        except TimeoutError: pass
        emit("on-phone-film",frames=optical("A"))
        select_and_cast("A"); stop_cast()
    except Exception as exc:
        emit("incomplete",kind=type(exc).__name__,ui=snapshot(),message=str(exc) if isinstance(exc,TimeoutError) else None)
        raise
    finally:
        if ad:emit("ad-samples",sampled_sends=ad.stop())
        if redirect:
            subprocess.run(["adb","shell","iptables","-t","nat","-D",*redirect],capture_output=True)
        if responder:
            subprocess.run(["adb","shell","pkill","-x","sevenlab-ssdp"],capture_output=True)
            responder.terminate()
        with (out/"dlna-source-events.json").open("w") as f:
            json.dump(renderer.events,f)
