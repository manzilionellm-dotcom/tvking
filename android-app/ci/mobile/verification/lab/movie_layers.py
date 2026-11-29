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
            image=clock.sample();image.save(output/(name+'.png'));return image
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
    adb('shell','am','force-stop',PACKAGE)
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
    start=time.monotonic();old=None;old_time=first=None;handled=False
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
            if not handled and now-start>1.5:
                try:clear_playback_intros(1.3)
                except (OSError,RuntimeError,subprocess.SubprocessError):pass
                handled=True
        time.sleep(.10)
    raise TimeoutError('Two advancing frames not observed in the composed display')


def open_movie(source):
    # Observe the category control on this actual fresh home. In smaller viewports
    # its initial position varies depending on the content count and system bars.
    for k in range(3):
        if press_composed(r'^(?:Movies|Films)$','home'+str(k),scrolls=2):break
        home();time.sleep(.7)
    else:raise TimeoutError('Movies button not read on the composed home')
    if not press_composed(r'LABMOVIE','movies',scrolls=4):raise TimeoutError('LABMOVIE title not read on the real category')
    detail=grab('real-film-action'); word_positions=words(detail)
    # The actual light Watch pill can be omitted by page-wide OCR on a dark screen.
    # Its adjacent Download label and the controlled title identify this specific row.
    download=next(((x,y) for t,x,y in word_positions if re.fullmatch(r'Download|Télécharger',t,re.I)),None)
    title=next(((x,y) for t,x,y in word_positions if re.fullmatch('LABMOVIE',t,re.I)),None)
    if title and download and title[1]<download[1]:
        y=download[1]; w=detail.width
        bright=[x for x in range(w//24,3*w//5) if min(detail.getpixel((x,y)))>230]
        if len(bright) > w//4:
            x=(min(bright)+max(bright))//2
            adb('shell','input','tap',str(x),str(y));return 'cinema detail, visible Watch button'
    if not click_visible(r'^(?:Watch|Resume|Regarder|Reprendre|Play)$',detail):
        raise TimeoutError('movie launch action unavailable')
    return 'cinema-detail'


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
    if dock or not passed or not returned:raise RuntimeError('movie full screen, captions or return failed')


def inspect_direct(source):
    from labui import open_fixture_group,hit_visible,clear_playback_intros
    from catalog_view import channel_visible
    home();time.sleep(1)
    row=open_fixture_group('LABGROUP000',r'LAB00000A')
    initial,txt=screen_state('direct-initial-list')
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
    if dock or not same or len(labels)<2:raise RuntimeError('Direct full screen, controls or list return failed')


NAMES='ALPHA BRAVO CHARLIE DELTA ECHO FOXTROT GOLF HOTEL INDIA JULIET KILO LIMA MIKE NOVEMBER OSCAR PAPA QUEBEC ROMEO SIERRA TANGO'.split()


def anchors(im):
    options=[]
    for word,x,y in words(im):
        w=re.sub('[^A-Za-z]','',word).upper()
        if w in NAMES and im.height*.17<y<im.height*.84:
            options.append((w,x,y))
    return options


def swipe_list(im):
    x=im.width//2
    adb('shell','input','swipe',str(x),str(round(im.height*.75)),str(x),str(round(im.height*.34)),'460')
    time.sleep(1.2)


def detail_matches(title,im):
    data=words(im)
    found_title=any(v.upper()==title for v,x,y in data)
    has_action=any(re.fullmatch(r'Download|Watch|Resume',v,re.I) for v,x,y in data)
    if not has_action:
        try: has_action=locate(r'(?im)^\s*(?:Download|Watch|Resume|Télécharger|Regarder|Reprendre)\s*$',2) is not None
        except Exception:pass
    return found_title and has_action


def inspect_restored_list(source):
    from PIL import ImageChops,ImageStat
    seed_movie();time.sleep(2)
    if not press_composed(r'^(?:Movies|Films)$','home-entry',scrolls=3):
        raise TimeoutError('Semantically identified Movies tile unavailable')
    im=grab('list-top');top={v[0] for v in anchors(im)};current=[];new=[]
    for k in range(1,10):
        swipe_list(im);im=grab('list-scroll-'+str(k));current=anchors(im)
        new=[v for v in current if v[0] not in top]
        if new and k>=3:break
    if not new:raise TimeoutError('No newly scrolled controlled visible film')
    selected=min(new,key=lambda v:abs(v[2]-im.height*.5));title,x,y=selected
    im.save(output/'list-before.png');log.emit('scroll-origin',film=title,position=[x,y],anchors_before=current,initial=sorted(top),swipes=k)
    adb('shell','input','tap',str(x),str(y));time.sleep(1)
    detail=grab('detail-before');visible=words(detail)
    if not any(w.upper()==title for w,x,y in visible):
        raise RuntimeError('Detail does not contain selected film name')
    action=click_visible(r'^(?:Watch|Regarder|Play|Resume|Reprendre)$',detail)
    if not action:
        download=next(((x,y) for t,x,y in visible if re.fullmatch(r'Download|Télécharger',t,re.I)),None)
        if download:
            y=download[1];bright=[x for x in range(detail.width//24,3*detail.width//5) if min(detail.getpixel((x,y)))>230]
            if len(bright)>detail.width//4:
                adb('shell','input','tap',str((min(bright)+max(bright))//2),str(y));action='visible Watch pill'
    if not action:raise TimeoutError('Watch action unavailable')
    motion=observe('A',27)
    # Sauvegarder plusieurs images avant reconnaissance de texte pour garder les contrôles visibles.
    texts=set();overlay=False;movies=[];dock=set()
    for attempt in range(3):
        frame=grab('playing-'+str(attempt));w,h=frame.size
        adb('shell','input','tap',str(round(w*.34)),str(round(h*.42)))
        shots=[]
        for offset in (.16,.32,.40):
            time.sleep(offset);shots.append(grab('overlay-'+str(attempt)+'-'+str(len(shots))))
        for frame in shots:
            movie=witness(frame)
            if movie:movies.append(movie)
            recognized=words(frame)
            footer=frame.crop((0,int(frame.height*.71),frame.width,frame.height))
            recognized.extend((v,x,y+int(frame.height*.71)) for v,x,y in words(footer,11))
            hits={v.lower() for v,x,y in recognized if re.fullmatch(r'Tracks|REC|Audio|EQ|Screen|Fit|Pause|Captions',v,re.I)}
            dock.update(v.lower() for v,x,y in recognized if y>frame.height*.82 and re.fullmatch(r'Home|Favorites|Sport|Search|Add',v,re.I))
            texts.update(hits)
            if movie and len(hits)>=2:overlay=True
        if overlay:break
    log.emit('composed-overlay',moving=motion,same_frame_controls_and_video=overlay,visible=sorted(texts),counters=movies,dock=sorted(dock))
    back();detail2=grab('detail-after-back');data=words(detail2)
    same_detail=detail_matches(title,detail2)
    log.emit('first-back-film',film=title,detail_visible=same_detail)
    if not same_detail:raise RuntimeError('First Android Back did not restore the original film detail')
    back();after=grab('list-after-back');later=anchors(after);ret=[j for j in later if j[0]==title];shift=None
    if ret:shift=min(abs(j[2]-selected[2]) for j in ret)
    if after.size!=im.size:raise RuntimeError('Viewport changed between consecutive Android Back gestures')
    crop=(round(.02*w),round(.22*h),round(.98*w),round(.84*h))
    avg=ImageStat.Stat(ImageChops.difference(im.crop(crop),after.crop(crop))).mean
    same=shift is not None and shift<=max(5,round(h*.012))
    log.emit('second-back-list',film=title,detail_returned=same_detail,exact_title_visible=bool(ret),anchors_after=later,
             before_xy=list(selected[1:]),after_xy=list(ret[0][1:]) if ret else None,vertical_delta_pixels=shift,viewport=[w,h],
             viewport_middle_rgb_mean_abs=[round(a,2) for a in avg],scroll_state_restored=same)
    if not same or not overlay or dock:raise RuntimeError('Visible film overlay, root route or original movie list position incomplete')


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
        inspect_restored_list(source)
except Exception as e:
    log.emit('failure',error=type(e).__name__,reason=str(e)[:130]);
    try:grab('at-failure')
    except Exception:pass
    raise
