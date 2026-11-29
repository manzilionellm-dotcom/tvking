"""Explicit Cast to a loopback-confined software DLNA renderer, on the installed LAB APK."""
from installed_apk import installed_digest
import hashlib
import io
import json
import os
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
scenario=os.environ.get('SEVEN_CINEMA_SCENARIO','strict')
if scenario not in ('strict','refuse','no-receiver'):raise ValueError('unexpected scenario')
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
    t=now();tap(tile)
    emit("physical-receiver-row-touch",bounds=tile.get("bounds"))
    until=t+14
    while now()<until and not any(e["event"]=="soap" and e["t"]>=t for e in renderer.events):
        time.sleep(.2)
    if not any(e["event"]=="soap" and e["t"]>=t for e in renderer.events):
        try:
            same=locate(r"7 MOTION LAB Renderer",1.5)
        except TimeoutError: same=None
        if same is not None:
            click(same)
            emit("still-visible-receiver-row",method="accessibility",bounds=same.get("bounds"))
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



from ui_state import wait_for_schema,candidate,button,click,curated_state
from poster_probe import screen,poster
from local_discovery import LocalDiscovery
from receiver_ad import Ad
from extended_ui import engine_anchor, player_at,home
with tempfile.TemporaryDirectory() as tmp,Renderer(Path(tmp)) as renderer:
    group=None;ad=None
    try:
        adb('reverse',f'tcp:{PORT}',f'tcp:{PORT}')
        adb('install','-r',str(apk),timeout=120)
        adb('shell','pm','clear',PACKAGE);isolate_app()
        adb('shell','pm','set-permission-flags',PACKAGE,'android.permission.POST_NOTIFICATIONS','user-set','user-fixed')
        expected=hashlib.sha256(apk.read_bytes()).hexdigest()
        assert installed_digest(PACKAGE,expected,apk.stat().st_size)==expected
        emit('installed',sha256=expected)
        launch();db='/data/user/0/'+PACKAGE+'/app_flutter/tv_king.db'
        wait_for_schema(db);adb('shell','am','force-stop',PACKAGE)
        adb('shell','/data/local/tmp/seven-seed-video',db,'8')
        uid=adb('shell','stat','-c','%u',db);assert uid.isdigit() and int(uid)>=10000
        adb('shell',f'chown {uid}:{uid} {db}*');launch()
        # Le récepteur réside sur la passerelle de l'émulateur. Seul le port
        # de notre mire y est joignable depuis cet UID, comme pour le Direct.
        uid=network_uid()
        rule=["OUTPUT","-p","tcp","-d","10.0.2.2","--dport",str(PORT),"-m","owner","--uid-owner",uid,"-j","ACCEPT"]
        adb("shell","iptables","-I",*rule)
        if scenario!='no-receiver':
            group=LocalDiscovery(lab,tmp,'10.0.2.2');emit('ssdp-loopback',**group.start())
            ad=Ad(lab,tmp,'10.0.2.2');ad.start()
        from labui import label
        poster_node=None
        for n in range(3):
            if n==0:launch()
            else:home()
            time.sleep(1.5)
            from extended_ui import dismiss_calibration
            postpone_optimizer()
            try:
                tab=candidate(r'^(Movies|Films|Cin.ma)$',22)
            except TimeoutError:
                screen().save(out/f'before-film-nav-{n}.png')
                emit('film-navigation-absence',attempt=n+1,state=curated_state())
                # Only dismiss the observed empty modal before relaunching the same app.
                adb('shell','input','keyevent','KEYCODE_BACK')
                continue
            tap(tab)
            deadline=now()+32;last_retry=now()
            while poster_node is None and now()<deadline:
                try:poster_node=poster(screen(),'castfilm')
                except (OSError,subprocess.SubprocessError):pass
                if poster_node is not None:break
                nodes=list(tree().iter('node'))
                hits=[item for item in nodes if re.search(r'(?im)^LABMOVIE$',label(item)) and item.get('package')==PACKAGE]
                if hits:poster_node=next((item for item in hits if item.get('clickable')=='true'),hits[0]);break
                still_home=any(re.search(r'From your channels|Your television|This device.s address|Votre télévision',label(item),re.I) for item in nodes)
                if still_home and now()-last_retry>4:
                    again=next((item for item in nodes if re.fullmatch(r'Movies|Films|Cin.ma',label(item),re.I)),None)
                    if again is not None:tap(again);last_retry=now()
                time.sleep(.25)
            if poster_node is not None:break
            emit('catalogue-entry-retry',attempt=n+1,state=curated_state())
        if poster_node is None:raise TimeoutError('visible controlled film poster unavailable')
        tap(poster_node);emit('actual-film-poster',bounds=poster_node.get('bounds'))
        watch_pattern=r'(?im)^\s*(Watch( now)?|Play( now)?|Resume|Regarder|Lire|Reprendre)\s*$'
        anchor=engine_anchor();t=now()
        def watch_detail(timeout):
            button=candidate(watch_pattern,timeout)
            emit('film-watch-control',bounds=button.get('bounds'),method='physical coordinates')
            tap(button)
        watch_detail(22)
        until=now()+10
        def full_get(since):
            return any(e['event']=='mp4-request' and e.get('range_header')!='bytes=0-0'
                       and e.get('agent')!='SevenMotionReceiver' and e['t']>=since for e in renderer.events)
        while now()<until and not full_get(t):
            time.sleep(.2)
        if not full_get(t):
            try:watch_detail(8)
            except TimeoutError:pass
        from labui import clear_playback_intros
        clear_playback_intros(2);permit_cellular(.8)
        phone=optical('A',34)
        emit('on-phone-film',frames=phone,operation_ms=round((now()-t)*1000),engine=player_at(anchor),source_mp4=any(e.get('format')=='mp4' and e.get('actor')=='phone' for e in renderer.events))
        if scenario=='strict':
            select_and_cast('A')
            stop_cast()
            from phone_cast_return import exercise
            try:
                detail=candidate(watch_pattern,12)
            except TimeoutError:
                outcome=exercise(apk,renderer,out,"film","A",emit)
            else:
                start=now();tap(detail)
                frames=optical("A",32)
                outcome=dict(ok=full_get(start),letter="A",frames=frames,
                  elapsed_ms=round((now()-start)*1000),server_phone_open=full_get(start),
                  visible_button_tapped=True,control="Watch/Resume on the film detail",bounds=detail.get("bounds"))
            emit("phone-after-stop",content="film",**outcome)
            if not outcome.get("ok") or not outcome.get("server_phone_open"):
                raise RuntimeError('voluntary film return not confirmed')
        elif scenario=='no-receiver':
            cast_button()
            notice=locate(r'No receiver|Aucun récepteur',32)
            visible=not any('7 MOTION LAB Renderer' in label(n) for n in tree().iter('node'))
            adb('shell','input','keyevent','KEYCODE_BACK')
            seen=optical('A',26)
            soap=any(e['event']=='soap' for e in renderer.events)
            emit('without-receiver',guidance_visible=bool(label(notice)),no_receiver=visible,
                phone_frames=seen,unexpected_soap=soap)
            if not visible or soap:raise RuntimeError('receiver appeared in empty network')
        else:
            cast_button()
            device=locate(r'7 MOTION LAB Renderer',30)
            start=now();renderer.refuse_classification=True;tap(device)
            until=now()+35
            while now()<until:
                refusals=[e for e in renderer.events if e['event']=='forced-classification-failure' and e['t']>=start]
                if refusals:break
                time.sleep(.1)
            if not refusals:raise TimeoutError('application did not issue classified source request')
            # Closing only the picker makes the native video visible; do not issue a Play.
            if any('7 MOTION LAB Renderer' in label(x) for x in tree().iter('node')):
                adb('shell','input','keyevent','KEYCODE_BACK')
            seen=optical('A',35);cut=refusals[0]['t']
            reopened=[e for e in renderer.events if e['event']=='slot-open' and e.get('actor')=='phone' and e['t']>=cut]
            delegated=any(e['event']=='soap' and e.get('action')=='Play' and e['t']>=start for e in renderer.events)
            emit('automatic-phone-recovery',phone_frames=seen,accepted_phone_opens=len(reopened),delegated=delegated)
            if len(reopened)!=1 or delegated:raise RuntimeError('failed handoff did not restore the single phone session')
    except Exception as ex:
        emit('cast-film-incomplete',error=type(ex).__name__,message=str(ex) if isinstance(ex,TimeoutError) else None,ui=curated_state());raise
    finally:
        if group:emit('ssdp-loopback-result',**group.stop())
        if ad:emit('ad-samples',sampled_sends=ad.stop())
        (out/'dlna-film-events.json').write_text(json.dumps(renderer.events))
