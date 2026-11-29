"""Verify controls and selected embedded subtitles on the composed 7 MOTION display."""
import csv
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageOps
from cinema_source import BASE, PORT, CinemaSource
from extended_ui import Log, dismiss_calibration, find, home, observe, snapshot
from installed_apk import installed_digest
from labui import PACKAGE, adb, label, launch, locate, tap, tree
from media_fixture import witness

apk, output = map(Path, sys.argv[1:]); output.mkdir(exist_ok=True, parents=True)
log = Log(output / 'movie-layers.jsonl')


def grab(name):
    image = Image.open(io.BytesIO(snapshot())).convert('RGB')
    image.save(output / (name + '.png'))
    return image


def words(image, paragraph=11):
    # OCR uses only grayscale contrast from the actual composed screenshot.
    gray = ImageOps.autocontrast(image.convert('L')).resize((image.width * 3, image.height * 3))
    blob = io.BytesIO(); gray.save(blob, format='PNG')
    run = subprocess.run(['tesseract','stdin','stdout','--psm',str(paragraph),'tsv'],input=blob.getvalue(),capture_output=True,timeout=12,check=True)
    result=[]
    for row in csv.DictReader(io.StringIO(run.stdout.decode()),delimiter='\t'):
        value=(row['text'] or '').strip()
        if value and float(row['conf']) >= 10:
            x=(int(row['left'])+int(row['width'])/2)/3
            y=(int(row['top'])+int(row['height'])/2)/3
            result.append((value,int(x),int(y)))
    return result


def click_visible(pattern, image):
    try:
        node=locate(pattern,1.5)
        left,top,right,bottom=map(int,re.findall(r'-?\d+',node.get('bounds','')))
        if 0 <= left < right <= image.width and 0 <= top < bottom <= image.height:
            tap(node); return 'semantic'
    except (TimeoutError, ValueError):pass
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
        adb('shell','input','swipe',str(image.width//2),str(int(image.height*.86)),str(image.width//2),str(int(image.height*.45)),'370');time.sleep(.4)
    raise TimeoutError('distinct Spanish subtitle row unavailable')


def captions():
    checks=[]
    for n in range(12):
        image=grab('caption-'+str(n)); w,h=image.size
        cutoff=h//4 if h>w else h//3
        crop=image.crop((0,cutoff,w,h)); read=' '.join(x[0] for x in words(crop))
        known=re.search(r'LAB\s+SUB\s+(ONE|TWO)',read,re.I)
        if not known:
            read=' '.join(x[0] for x in words(image));known=re.search(r'LAB\s+SUB\s+(ONE|TWO)',read,re.I)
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
        im=grab(stage+str(k)); seen=words(im)
        for value,x,y in seen:
            if re.search(pattern,value,re.I):
                adb('shell','input','tap',str(x),str(y)); time.sleep(.75); return True
        if k>0 and k<=scrolls:
            adb('shell','input','swipe',str(im.width//2),str(int(im.height*.74)),str(im.width//2),str(int(im.height*.38)),'315')
        time.sleep(.55)
    return False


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


def inspect_movie(source):
    seed_movie();time.sleep(2)
    try: route=open_movie(source)
    except (TimeoutError,RuntimeError,subprocess.SubprocessError) as e:
        log.emit('cinema-navigation',reason=str(e)[:150]);route=open_media_row()
    log.emit('fixture-route',mode=route,setup='blank synthetic catalogue before real tap')
    try:motion=observe('A',18)
    except TimeoutError:motion=None
    log.emit('movie',motion=motion,source_count=sum(e['resource']=='movie' for e in source.events));grab('movie')
    if not any(e['resource']=='movie' for e in source.events):raise RuntimeError('controlled movie was never requested')
    open_tracks();choose_subtitle();return captions()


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
        if not inspect_movie(source):raise RuntimeError('selected subtitle phrase not witnessed in composed pixels')
except Exception as e:
    log.emit('failure',error=type(e).__name__,reason=str(e)[:130]);
    try:grab('at-failure')
    except Exception:pass
    raise
