"""Verify controls and selected embedded subtitles on the composed 7 MOTION display."""
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from xml.etree import ElementTree as ET
from pathlib import Path

from PIL import Image, ImageOps
from input_space import logical_image
from cinema_source import BASE, PORT, CinemaSource
from extended_ui import Log, dismiss_calibration, find, home, observe, snapshot
from installed_apk import installed_digest
from labui import PACKAGE, adb, label, launch, locate, tap, tree
from media_fixture import witness

apk, output = map(Path, sys.argv[1:]); output.mkdir(exist_ok=True, parents=True)
log = Log(output / 'movie-layers.jsonl')


from emulator_display import EmulatorDisplay
clock=EmulatorDisplay(lambda task,**values:log.emit(task,**values))


def grab(name):
    for i in range(4):
        try:
            image=clock.sample();image.save(output/(name+'.png'));return logical_image(image)
        except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as ex:
            log.emit('retry-screen',operation=name,attempt=i+1,error=type(ex).__name__)
            if i==3:raise
            time.sleep(.4)


def words(image, paragraph=11):
    scale=min(2.25,1200/max(image.height,image.width))
    gray=ImageOps.autocontrast(image.convert('L')).resize((round(image.width*scale),round(image.height*scale)))
    blob=io.BytesIO();gray.save(blob,format='PNG')
    try:
        run=subprocess.run(['tesseract','stdin','stdout','--psm',str(paragraph),'tsv'],input=blob.getvalue(),capture_output=True,
                           timeout=19,check=True,env=dict(os.environ,OMP_THREAD_LIMIT='1'))
    except (OSError,subprocess.SubprocessError) as err:
        log.emit('ocr-unavailable',kind=type(err).__name__,size=gray.size);return []
    result=[]
    for row in csv.DictReader(io.StringIO(run.stdout.decode()),delimiter='\t'):
        value=(row['text'] or '').strip()
        if value and float(row['conf']) >= 10:
            x=(int(row['left'])+int(row['width'])/2)/scale
            y=(int(row['top'])+int(row['height'])/2)/scale
            result.append((value,int(x),int(y)))
    return result


def click_visible(pattern, image):
    try:
        node=locate(pattern,1.5)
        left,top,right,bottom=map(int,re.findall(r'-?\d+',node.get('bounds','')))
        if 0 <= left < right <= image.width and 0 <= top < bottom <= image.height:
            tap(node); return 'semantic'
    except (ET.ParseError, TimeoutError, ValueError, OSError, subprocess.SubprocessError):pass
    for value,x,y in words(image):
        if re.search(pattern,value,re.I):
            adb('shell','input','tap',str(x),str(y)); return 'visible text'
    return None


def open_tracks():
    for i in range(4):
        image=grab('controls-'+str(i)); action=click_visible(r'^(?:Tracks|Pistes)$',image)
        if action:
            log.emit('controls',action=action,selected='tracks',viewport=list(image.size)); return
        adb('shell','input','tap',str(image.width//2),str(image.height//2));time.sleep(.45)
    raise TimeoutError('tracks control unavailable')


def choose_subtitle():
    pattern=r'(?:Spanish|Espagnol|Espa.ol|\bSPA\b)'
    for n in range(6):
        image=grab('tracks-'+str(n));action=click_visible(pattern,image)
        if action:
            time.sleep(.55);grab('selected-subtitle');log.emit('selection',action=action,track='spa');
            # The sheet keeps the selected tick visible. Tap outside the sheet per the real UI.
            adb('shell','input','tap',str(image.width//2),str(int(image.height*.10)));return
        adb('shell','input','swipe',str(image.width//2),str(int(image.height*.78)),str(image.width//2),str(int(image.height*.45)),'420');time.sleep(.4)
    raise TimeoutError('distinct Spanish subtitle row unavailable')


def captions():
    checks=[]
    for n in range(12):
        image=grab('caption-'+str(n)); w,h=image.size
        cutoff=h//4 if h>w else h//3
        crop=image.crop((0,cutoff,w,h)); read=' '.join(x[0] for x in words(crop))
        known=re.search(r'LAB\s+SUB\s+(ONE|TWO)',read,re.I)
        if not known:
            for lo,hi in ((.55,.98),(.72,.98),(.82,.98)):
                narrow=image.crop((w//9,int(h*lo),w*8//9,int(h*hi)))
                read=' '.join(x[0] for x in words(narrow,6))
                known=re.search(r'LAB\s+SUB\s+(ONE|TWO)',read,re.I)
                if known:break
        checks.append({'marker':witness(image),'cue':known.group(0).upper() if known else None})
        if sum(x['cue'] is not None for x in checks)>=2:break
        time.sleep(.55)
    log.emit('displayed-subtitles',samples=checks)
    return any(x['cue'] for x in checks)


def seed_movie():
    db='/data/user/0/'+PACKAGE+'/app_flutter/tv_king.db'
    # The warm-up activity creates this disposable database. On a busy host,
    # Android can finish the stop after the host-side binder call has timed out.
    deadline=time.monotonic()+120
    for attempt in (1,2,3):
        try:
            adb('shell','am','force-stop',PACKAGE,timeout=30)
        except subprocess.TimeoutExpired:
            log.emit('fixture-stop-timeout',attempt=attempt)
        until=min(deadline,time.monotonic()+30)
        while time.monotonic()<until:
            try:
                probe=subprocess.run(['adb','shell','pidof',PACKAGE],timeout=12,capture_output=True)
            except subprocess.TimeoutExpired:
                log.emit("fixture-pid-query-timeout",attempt=attempt)
                continue
            if probe.returncode==1 and not probe.stdout.strip():
                break
            time.sleep(0.5)
        else:
            continue
        break
    else:
        raise TimeoutError('Unable to confirm the QA process stopped before seeding')
    # Only a blank, dedicated QA application database is eligible.
    adb('shell','/data/local/tmp/seven-caption-movie',db)
    uid=adb('shell','stat','-c','%u',db); assert uid.isdigit() and int(uid)>=10000
    adb('shell',f'chown {uid}:{uid} {db}*');launch()


def press_composed(pattern, stage, scrolls=0):
    for k in range(scrolls+2):
        im=grab(stage+str(k))
        try:
            node=locate(pattern,1.2)
            left,top,right,bottom=map(int,re.findall(r'-?\d+',node.get('bounds','')))
            if left<right and top<bottom and 0<=top<im.height*.88 and 0<=left<im.width:
                tap(node);time.sleep(.75);return True
        except (ET.ParseError,ValueError,TimeoutError,OSError,subprocess.SubprocessError):pass
        seen=words(im)
        for value,x,y in seen:
            if re.search(pattern,value,re.I):
                adb('shell','input','tap',str(x),str(y)); time.sleep(.75); return True
        if k>0 and k<=scrolls:
            adb('shell','input','swipe',str(im.width//2),str(int(im.height*.74)),str(im.width//2),str(int(im.height*.38)),'315')
        time.sleep(.55)
    return False


def observe(expected,timeout=24):
    from labui import clear_playback_intros
    start=time.monotonic();old=None;old_time=first=None
    next_dialog_check=start+1.5
    while time.monotonic()-start<timeout:
        try:image=clock.sample();now=time.monotonic();mark=witness(image)
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):continue
        if mark and mark[0]==expected:
            if first is None:first=now
            if old and old[1]!=mark[1] and 0<(mark[1]-old[1])%256<max(8,24*(now-old_time)+6):
                return dict(channel=expected,previous=old[1],frame=mark[1],first=first,observed_at=now)
            old=mark;old_time=now
        else:
            old=None
            # Android's first-stream consent can arrive after the initial transition.
            # Check again while the expected video is absent, including after a late dialog.
            if now>=next_dialog_check:
                try:
                    handled=clear_playback_intros(2)
                    if handled:log.emit('playback-consent',dialogs=handled)
                except (OSError,RuntimeError,subprocess.SubprocessError):pass
                next_dialog_check=time.monotonic()+2
        time.sleep(.10)
    raise TimeoutError('Two advancing frames not observed in the composed display')


def enter_movies():
    # The emulator's composed screen can lag behind the accessibility tree during launch.
    # Home's dark Movies chip is legible in its own bounds at native resolution.
    deadline=time.monotonic()+115
    touches=0
    while time.monotonic()<deadline:
        image=grab('enter-catalog-latest')
        try:
            nodes=[n for n in tree().iter('node') if n.get('package')==PACKAGE]
        except (ET.ParseError,subprocess.SubprocessError):
            time.sleep(0.6)
            continue
        labels=[label(n).strip() for n in nodes]
        if any(re.search(r'LABMOVIE',value,re.I) for value in labels):
            log.emit('catalog-visible',touches=touches)
            return
        if any(re.fullmatch(r'Downloaded|Downloaded movies|Series|Séries|Téléchargés',value,re.I) for value in labels) and any(re.fullmatch(r'Movies|Films',value,re.I) for value in labels):
            log.emit('catalog-visible',touches=touches)
            return
        # Some Flutter builds group the entire tab bar in one semantics node.
        # Read the printed home chip itself, keeping the physical input geometry.
        w,h=image.size
        tile=(round(.18*w),round(.20*h),round(.39*w),round(.275*h))
        found=[(x+tile[0],y+tile[1]) for value,x,y in words(image.crop(tile),7)
               if re.fullmatch(r'Movies|Films',value,re.I)]
        if touches<3 and len(found)==1:
            x,y=found[0]
            adb('shell','input','tap',str(x),str(y))
            touches+=1
            log.emit('catalog-tap',control='Movies/Films',method='recognized visible word',point=[x,y],logical_size=[w,h])
            time.sleep(2)
            continue
        for node in nodes:
            if not re.fullmatch(r'Movies|Films',label(node).strip(),re.I):
                continue
            bounds=tuple(map(int,re.findall(r'-?\d+',node.get('bounds',''))))
            if len(bounds)!=4:continue
            left,top,right,bottom=bounds
            if not (0<=left<right<=image.width and 0<=top<bottom<=image.height):
                continue
            if any(re.fullmatch(r'Movies|Films',word,re.I) for word,_,_ in words(image.crop(bounds),7)):
                tap(node)
                touches+=1
                log.emit('catalog-tap',control=label(node),bounds=bounds)
                time.sleep(1.6)
                break
        time.sleep(0.6)
    raise TimeoutError('Movies catalogue did not become visibly interactive')


def open_movie(source):
    from poster_probe import poster
    from seven_film_ui import watch_button
    enter_movies()
    deadline=time.monotonic()+90
    next_poster_tap=0
    while time.monotonic()<deadline:
        image=grab('actual-film-route')
        button=watch_button(image)
        if button is not None:
            tap(button)
            log.emit('watch-button-visible',bounds=button.get('bounds'))
            return 'visible fixture poster and Watch action'
        # A semantics tree may show the film list while Home or the launch screen is still drawn.
        # Wait for the authored cover on the compositor before attempting to open its detail.
        tile=poster(image,'castfilm')
        if tile is not None and time.monotonic()>=next_poster_tap:
            tap(tile)
            log.emit('fixture-poster-visible',bounds=tile.get('bounds'))
            next_poster_tap=time.monotonic()+5
        time.sleep(.20)
    raise TimeoutError('Visible fixture cover / Watch action not confirmed')


def open_media_row():
    from labui import open_fixture_group, hit_visible
    home();time.sleep(1)
    row=open_fixture_group('LABGROUP000',r'LAB00000A');hit_visible(row,dock=True)
    return 'real-live-row-with-same-MP4'


def screen_state(stage, bottom=False):
    image=grab(stage)
    w,h=image.size
    target=image.crop((0,round(.80*h),w,h)) if bottom else image
    positions=words(target)
    found=[v for v,x,y in positions]
    footer=[v for v,x,y in positions if bottom or y>.80*h]
    dock={v.lower() for v in footer if re.fullmatch(r'Home|Favorites|Sport|Search|Add|Accueil|Favoris|Recherche|Ajouter',v,re.I)}
    text=' '.join(found)
    log.emit('visible-screen',label=stage,dock_words=sorted(dock),marker=witness(image),viewport=[w,h],recognized=' '.join(re.findall(r'LAB[A-Za-z0-9]*|Watch|Resume|REC|Tracks',text,re.I))[:200])
    return dock,text


def back():
    adb('shell','input','keyevent','KEYCODE_BACK')
    time.sleep(1)


def inspect_movie(source):
    route=open_movie(source)
    log.emit('fixture-route',mode=route,setup='empty disposable catalogue, real Cinema detail and Watch')
    motion=observe('A',25); log.emit('movie',motion=motion,source_count=sum(e['resource']=='movie' for e in source.events))
    dock,_=screen_state('film-composed',True)
    passed=False
    try:
        open_tracks();choose_subtitle();passed=captions()
    finally:
        # Close any remaining sheet first, then leave the full-screen route.
        for i in range(3):
            back();returned,text=screen_state('film-return-'+str(i))
            if re.search(r'LABMOVIE',text,re.I) and re.search(r'Download|Watch|Resume',text,re.I):break
        log.emit('film-return',detail=bool(re.search(r'LABMOVIE',text,re.I) and re.search(r'Download|Watch|Resume',text,re.I)),dock=sorted(returned))
    if dock or not passed or not returned or not (re.search(r'LABMOVIE',text,re.I) and re.search(r'Download|Watch|Resume',text,re.I)):
        raise RuntimeError('movie full screen, captions or return failed')


def inspect_direct(source):
    from labui import open_fixture_group,hit_visible,clear_playback_intros
    from catalog_view import channel_visible
    home()
    deadline=time.monotonic()+95
    while time.monotonic()<deadline:
        try:
            row=open_fixture_group('LABGROUP000',r'LAB00000A')
        except (ET.ParseError,TimeoutError,subprocess.SubprocessError):
            time.sleep(.5)
            continue
        initial,txt=screen_state('direct-initial-list')
        if re.search(r'LABGR[0O]UP',txt,re.I):
            break
        time.sleep(.5)
    else:
        raise TimeoutError('Could not confirm the rendered fixture category')

    hit_visible(row,dock=True);clear_playback_intros(2)
    a=observe('A',25);w,h=grab('direct-A').size
    t=time.monotonic()
    adb('shell','input','swipe',str(round(.44*w)),str(round(.80*h)),str(round(.44*w)),str(round(.20*h)),'265')
    motion=observe('B',25);delay=round(1000*(motion['observed_at']-t));screen_state('direct-B')
    labels=set();dock=set()
    for attempt in range(3):
        image=grab('direct-controls-'+str(attempt))
        ds,words_visible=screen_state('direct-controls-read-'+str(attempt))
        if not dock:dock=ds
        labels.update(re.findall(r'\b(?:REC|Tracks|Audio|Screen|Pause|Cast|EQ)\b',words_visible,re.I))
        if len(labels)>=2:break
        adb('shell','input','tap',str(w//2),str(h//2));time.sleep(.35)
    back();returned,txt=screen_state('direct-return-list')
    same=channel_visible(tree(),PACKAGE,'LAB00000A','LABGROUP000') is not None
    log.emit('direct-result',A=a,B=motion,gesture_to_B_ms=delay,controls=sorted(labels),dock=sorted(dock),
             initial_list_dock=sorted(initial),return_dock=sorted(returned),returned_to_exact_group=same,
             http_B=any(e.get('source')=='B' and not e.get('independent') and e['t']>=t for e in source.events))
    if dock or not same or len(labels)<2 or not any(e.get('source')=='B' and not e.get('independent') and e['t']>=t for e in source.events):raise RuntimeError('Direct full screen, controls or list return failed')


if not (adb('shell','getprop','ro.kernel.qemu')=='1' or adb('shell','getprop','ro.boot.qemu')=='1'):
    raise RuntimeError('disposable Android emulator required')
with apk.open('rb') as f: expected=hashlib.file_digest(f,'sha256').hexdigest()
log.emit('installed',sha256=installed_digest(PACKAGE,expected,apk.stat().st_size))
if int(adb('shell','getprop','ro.build.version.sdk'))>=33:
    adb('shell','pm','grant',PACKAGE,'android.permission.POST_NOTIFICATIONS')
# device.sh has already installed and isolated this exact APK on a fresh device.
launch()
try:
    with tempfile.TemporaryDirectory() as temp, CinemaSource(temp) as source:
        adb('reverse',f'tcp:{PORT}',f'tcp:{PORT}')
        streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=codec_name,codec_type,width,height:stream_tags=language','-of','json',str(Path(temp)/'feature-A.mp4')]))['streams']
        log.emit('fixture',streams=streams)
        assert any(t['codec_type']=='subtitle' and t['tags']['language']=='spa' for t in streams)
        seed_movie();time.sleep(2)
        success=log.try_stage('cinema-route',lambda:inspect_movie(source))
    from media_fixture import Fixture,PORT as LIVE_PORT
    with tempfile.TemporaryDirectory() as live_temp, Fixture(live_temp) as live:
        adb('reverse',f'tcp:{LIVE_PORT}',f'tcp:{LIVE_PORT}')
        direct=log.try_stage('direct-route',lambda:inspect_direct(live))
    if not success or not direct:raise RuntimeError('Full-screen route validation incomplete')
except Exception as e:
    log.emit('failure',error=type(e).__name__,reason=str(e)[:130]);
    try:grab('at-failure')
    except Exception:pass
    raise

