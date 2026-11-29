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

    assert installed_digest(PACKAGE,expected,apk.stat().st_size)==expected
    emit("installed",sha256=expected)
    launch()
    frame=cast_fixture_phone(BASE+"/catalog.m3u")
    emit("phone-before-picker",frames=[frame["previous"], frame["frame"]],receiver="no software renderer advertised")



def cast_button():
    from ui_state import click
    try:control=reveal(r"Send to a TV|Casting.*manage|Envoyer.*télé|Diffusion.*gérer")
    except TimeoutError:
        from poster_probe import screen
        from cast_glyph import find as cast_icon
        control=None
        for attempt in range(3):
            screenshot=screen();control,score=cast_icon(screenshot)
            if control is not None:
                emit("cast-control-pixels",match_iou=score);break
            w,h=screenshot.size;adb("shell","input","tap",str(int(w*.36)),str(int(h*.42)));time.sleep(.22)
        if control is None:raise
    click(control)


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
    from ui_state import click
    t=now();click(tile)
    receiver_image(mark,t)


def stop_cast():
    from remote_controls import control
    button=control(apk,"stop",emit);t=now();tap(button)
    while now()-t<20:
        stop=any(e["event"]=="soap" and e["action"]=="Stop" and e["t"]>=t for e in renderer.events)
        closed=any(e["event"]=="slot-close" and e["actor"]=="receiver" and e["t"]>=t for e in renderer.events)
        if stop and closed:break
        time.sleep(.2)
    emit("receiver-stop",soap_stop=stop,receiver_closed=closed)



fixtures = None
with tempfile.TemporaryDirectory() as tmp,Renderer(Path(tmp)) as renderer:
    redirect=[]
    responder=None; ad=None; group=None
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
        try:phone=optical("A")
        except TimeoutError:phone=[]
        emit("dismiss-no-receiver",phone_frames=phone)
        from local_discovery import LocalDiscovery
        group=LocalDiscovery(lab,tmp,"127.0.0.1")
        emit("ssdp-loopback",**group.start())
        from receiver_ad import Ad
        ad=Ad(lab,tmp,"127.0.0.1");ad.start()
        emit("discovery-fixture",mode="test-only local unicast advertisement; subsequent device XML, SOAP and decoder are genuine")
        from ui_state import click,button,candidate,curated_state
        try:
            select_and_cast("A")
            try:
                from remote_controls import control
                next_button=control(apk,"next",emit);before=now();tap(next_button);receiver_image("B",before)
            except Exception as ex:emit("receiver-zap-incomplete",error=type(ex).__name__)
            stop_cast()
            try:
                click(reveal(r"^Play$|^Lecture$|^Lire$"))
                emit("phone-resume",phone_frames=optical("B"))
            except TimeoutError:emit("phone-resume",phone_frames=None)
        except Exception as exc:
            emit("live-cast-incomplete",kind=type(exc).__name__,ui=snapshot())
        # Repeat the explicit cinema route even if live handoff, swipe or Stop failed.
        # Clear the synthetic renderer's old session and wait for its test slot to close.
        renderer.stop();adb("shell","am","force-stop",PACKAGE);time.sleep(1);launch()
        button(r"^(Movies|Films|Cin.ma)$",30)
        from poster_probe import poster,screen
        try:
            movie=poster(screen(),"castfilm")
            if movie is None:movie=candidate(r"LABMOVIE",15)
        except TimeoutError:
            from extended_ui import dimensions
            w,h=dimensions()
            movie=None
            for n in tree().iter('node'):
                if n.get('package')!=PACKAGE or n.get('clickable')!='true':continue
                box=list(map(int,re.findall(r'-?\d+',n.get('bounds',''))))
                if len(box)==4 and box[3]-box[1]>h*.15 and box[1]>h*.24 and box[3]<h*.88:
                    movie=n;break
            if movie is None:raise TimeoutError("sole controlled movie poster unavailable")
        click(movie)
        try:button(r"^(Play|Watch|Watch now|Lire|Regarder|Resume|Reprendre)$",10)
        except TimeoutError:pass
        try:frames=optical("A",30)
        except TimeoutError:frames=None
        emit("on-phone-film",frames=frames)
        select_and_cast("A");stop_cast()
    except Exception as exc:
        import traceback
        emit("incomplete",kind=type(exc).__name__,ui=snapshot(),message=str(exc) if isinstance(exc,TimeoutError) else None,
             stack=[(Path(f.filename).name,f.lineno,f.name) for f in traceback.extract_tb(exc.__traceback__)[-6:]])
        raise
    finally:
        if group:emit("ssdp-loopback-result",**group.stop())
        if ad:emit("ad-samples",sampled_sends=ad.stop())
        if redirect:
            subprocess.run(["adb","shell","iptables","-t","nat","-D",*redirect],capture_output=True)
        if responder:
            subprocess.run(["adb","shell","pkill","-x","sevenlab-ssdp"],capture_output=True)
            responder.terminate()
        active={};intervals=[];peak=0;refusals=0
        for e in renderer.events:
            if e['event']=='slot-open':active[e['id']]=e;peak=max(peak,len(active))
            if e['event']=='slot-close' and e['id'] in active:
                st=active.pop(e['id']);intervals.append({'actor':st['actor'],'letter':st['letter'],'s':round(e['t']-st['t'],3)})
            if e['event']=='slot-refused':refusals+=1
        emit("controlled-source-sessions",max_simultaneous_accepted=peak,refused=refusals,closed=intervals,
             open_at_measurement=[a['actor'] for a in active.values()])
        with (out/"dlna-source-events.json").open("w") as f:
            json.dump(renderer.events,f)
