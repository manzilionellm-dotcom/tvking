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
from normal_input import open_form, enter_actual, wait_result, find as find_field, hide_ime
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


def import_personal(source):
    open_form('xtream')
    observed=enter_actual('xtream',[BASE,'lab','lab'])
    if hide_ime():adb('shell','input','keyevent','4');time.sleep(.45)
    grab('filled-personal-form')
    button=wait_result(lambda root:find_field(root,r'Load my channels|Charger mes cha'),14)
    tap(button);deadline=time.monotonic()+20
    while not source.events and time.monotonic()<deadline:time.sleep(.22)
    log.emit('form',fields_confirmed=observed,supplier=[e['resource'] for e in source.events])
    if not source.events:raise RuntimeError('normal form produced no request to the controlled Xtream source')
    dismiss_calibration(14);home()
    locate(r'^Movies$|^Films$',35)


def seed_movie():
    db='/data/user/0/'+PACKAGE+'/app_flutter/tv_king.db'
    adb('shell','am','force-stop',PACKAGE)
    # Only a blank, dedicated QA application database is eligible.
    adb('shell','/data/local/tmp/seven-caption-movie',db)
    uid=adb('shell','stat','-c','%u',db); assert uid.isdigit() and int(uid)>=10000
    adb('shell',f'chown {uid}:{uid} {db}*');launch()


def movie_button():
    try:
        category=find(r'^Movies$|^Films$',limit=3);tap(category)
        tap(find(r'LABMOVIE',limit=3));return find(r'^Watch$|^Resume$|^Regarder$|^Reprendre$',limit=2)
    except TimeoutError:
        home();tap(find(r'^Search$|^Recherche$|^Rechercher$',limit=2))
        from extended_ui import cells, write_field
        write_field(cells()[0],'LABMOVIE')
        result=next((n for n in tree().iter('node') if n.get('class')!='android.widget.EditText' and 'LABMOVIE' in label(n) and n.get('enabled')=='true'),None)
        if result is None:raise TimeoutError('controlled movie title unavailable in search')
        tap(result);return find(r'^Watch$|^Resume$|^Regarder$|^Reprendre$',limit=3)


def inspect_movie(source):
    try:
        import_personal(source);log.emit('fixture-route',mode='personal-Xtream-input')
    except (RuntimeError,TimeoutError,subprocess.SubprocessError) as error:
        grab('personal-import-outcome');log.emit('personal-form-failure',reason=str(error)[:130],requests=[e['resource'] for e in source.events])
        seed_movie();log.emit('fixture-route',mode='seeded blank catalogue; actual movie screen')
    button=movie_button();tap(button)
    try: motion=observe('A',20)
    except TimeoutError: motion=None
    log.emit('movie',motion=motion,source_count=sum(e['resource']=='movie' for e in source.events));grab('movie')
    open_tracks();choose_subtitle();return captions()


if not (adb('shell','getprop','ro.kernel.qemu')=='1' or adb('shell','getprop','ro.boot.qemu')=='1'):
    raise RuntimeError('disposable Android emulator required')
with apk.open('rb') as f: expected=hashlib.file_digest(f,'sha256').hexdigest()
log.emit('installed',sha256=installed_digest(PACKAGE,expected,apk.stat().st_size))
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
