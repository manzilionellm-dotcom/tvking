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
    from phone_cast_return import display
    previous=None;until=now()+timeout
    with tempfile.TemporaryDirectory() as folder:
        while now()<until:
            try:im=display(folder);mark=witness(im)
            except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):mark=None
            if mark and mark[0]==channel:
                if previous is not None and 0<(mark[1]-previous)%256<128:return [previous,mark[1]]
                previous=mark[1]
            else:previous=None
    raise TimeoutError('advancing film unavailable on composed phone display')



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
    from film_visible_stop import visible
    from labui import accessibility
    from film_stop_snapshot import snapshot
    def record(stage,target):
        try:snapshot(stage,target,apk,out,renderer)
        except Exception as exc:emit("film-stop-capture-unavailable",step=stage,error=type(exc).__name__,detail=str(exc)[:110])
    def transport_after(t, seconds):
        end=t+seconds
        while now()<end:
            stops=[e["t"] for e in renderer.events if e["event"]=="soap" and e.get("action")=="Stop" and e["t"]>=t]
            closes=[e["t"] for e in renderer.events if e["event"]=="slot-close" and e.get("actor")=="receiver" and e["t"]>=t]
            if stops and closes:
                return dict(soap_stop=True,receiver_closed=True,stop_ms=round((stops[0]-t)*1000),close_ms=round((closes[0]-t)*1000))
            time.sleep(.15)
        return dict(soap_stop=bool(stops),receiver_closed=bool(closes))
    node=visible(apk,emit)
    record("01-before-physical",node)
    node=visible(apk,emit)
    now_t=now()
    emit("film-stop-gesture",method="physical visible foreground square",bounds=node.get("bounds"))
    tap(node)
    time.sleep(.4)
    record("02-after-physical",node)
    result=transport_after(now_t,50)
    record("03-end-physical",node)
    emit("film-stop-first-window",**result)
    if not (result["soap_stop"] and result["receiver_closed"]):
        # No Back, other control or fixture cleanup precedes this observation.
        # Reacquire the genuine Stop glyph only if the remote is still visible.
        node=visible(apk,emit,limit=12,require_node=True)
        record("04-before-semantic",node)
        now_t=now()
        if not accessibility(node,"click_exact"):
            emit("receiver-stop",**result)
            raise RuntimeError("The retained genuine Stop control did not expose its Android accessibility action")
        emit("film-stop-gesture",method="Android action restricted to exact bounds of visible square",bounds=node.get("bounds"))
        time.sleep(.4)
        record("05-after-semantic",node)
        result=transport_after(now_t,30)
        record("06-end-semantic",node)
    if not (result["soap_stop"] and result["receiver_closed"]):
        emit("receiver-stop",**result)
        raise RuntimeError("Stop was not established before any voluntary return gesture")
    time.sleep(3)
    restarted=any(e["event"]=="slot-open" and e.get("actor")=="receiver"
                  and e["t"]>now_t+result["close_ms"]/1000+.03 for e in renderer.events)
    emit("receiver-stop",**result,receiver_reopened_without_gesture=restarted)
    if restarted:
        raise RuntimeError("Receiver reopened before voluntary local playback")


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
        adb('shell','pm','grant',PACKAGE,'android.permission.POST_NOTIFICATIONS')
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
        from labui import label,clear_playback_intros
        from phone_cast_return import display
        from seven_film_ui import caption,permission_dialog,watch_button
        ui_dir=Path(tmp)/'ui';ui_dir.mkdir()
        watch_pattern=r'(?im)^\s*(Watch( now)?|Play( now)?|Resume|Regarder|Lire|Reprendre)\s*$'
        def current():return display(str(ui_dir))
        def find_movie_action(kind,timeout):
            end=now()+timeout;last=now()-5
            while now()<end:
                try:im=current()
                except (subprocess.SubprocessError,OSError,ValueError,RuntimeError):continue
                if kind=='watch':node=watch_button(im)
                elif kind=='movies':node=caption(im,(.14,.18,.42,.30),r'Movies|Films|Cinéma',7)
                else:node=poster(im,'castfilm')
                if node is not None:
                    visible_dialog=permission_dialog(im)
                    if visible_dialog is None:return node
                    im.save(out/'system-permission-controller.png')
                    emit('system-dialog',process='Android Permission controller',action='Close app',target_is_7motion=False)
                    tap(visible_dialog);time.sleep(1);continue
                if now()-last>4:
                    close=permission_dialog(im)
                    if close is not None:
                        im.save(out/'system-permission-controller.png')
                        emit('system-dialog',process='Android Permission controller',action='Close app',target_is_7motion=False)
                        tap(close);time.sleep(1)
                    else:
                        try:ns=list(tree().iter('node'))
                        except Exception:ns=[]
                        pattern={'movies':r'(?im)^\s*(Movies|Films|Cin.ma)\s*$','watch':watch_pattern,'poster':r'(?im)^LABMOVIE$'}[kind]
                        nodes=[n for n in ns if n.get('package')==PACKAGE and re.search(pattern,label(n))]
                        if nodes:return next((n for n in nodes if n.get('clickable')=='true'),nodes[0])
                    last=now()
                time.sleep(.12)
            im=current();im.save(out/f'missing-{kind}.png')
            raise TimeoutError('visible film control unavailable '+kind)
        selected=None
        for n in range(2):
            if n:home()
            else:launch()
            try:
                tab=find_movie_action('movies',35);tap(tab)
                selected=find_movie_action('poster',32);break
            except TimeoutError:emit('catalogue-entry-retry',attempt=n+1)
        if selected is None:raise TimeoutError('visible film poster unavailable')
        tap(selected);emit('actual-film-poster',bounds=selected.get('bounds'))
        anchor=engine_anchor();t=now()
        def watch_detail(timeout):
            button=find_movie_action('watch',timeout)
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
            steps=[]
            try:detail=find_movie_action('watch',7)
            except TimeoutError:
                adb('shell','input','keyevent','KEYCODE_BACK');steps.append('Back')
                try:detail=find_movie_action('watch',8)
                except TimeoutError:
                    tile=find_movie_action('poster',12);tap(tile);steps.append('same-film poster')
                    detail=find_movie_action('watch',12)
            start=now();tap(detail);steps.append('Watch/Resume')
            frames=optical("A",32)
            outcome=dict(ok=full_get(start),letter="A",frames=frames,
                elapsed_ms=round((now()-start)*1000),server_phone_open=full_get(start),
                visible_button_tapped=True,control="Watch/Resume on the film detail",steps=steps,bounds=detail.get("bounds"))
            emit("phone-after-stop",content="film",**outcome)
            if not outcome.get("ok") or not outcome.get("server_phone_open"):
                raise RuntimeError('voluntary film return not confirmed')
        elif scenario=='no-receiver':
            cast_button()
            try:notice=locate(r'No receiver|Aucun récepteur',15)
            except TimeoutError:
                im=current()
                receiver_word=caption(im,(.02,.1,.98,.94),r'receiver[.,]?|récepteur[.,]?',11)
                vpn_word=caption(im,(.02,.1,.98,.94),r'VPN[.,]?',11)
                if receiver_word is None or vpn_word is None:raise
                im.save(out/'no-receiver-guidance.png')
                notice=receiver_word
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

