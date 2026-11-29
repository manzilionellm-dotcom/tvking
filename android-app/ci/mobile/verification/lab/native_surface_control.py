"""Contrôle du rendu de la même source dans Android MediaPlayer puis lecture des surfaces."""
import io
import re
import subprocess
import time
from pathlib import Path
from PIL import Image
from labui import adb, PACKAGE
from media_fixture import witness
from decoder_gap import safe
from frame_motion import forward

DRIVER = 'seven.motion.audit'


def android_state(package):
    """Restreindre les sorties partagées à la fenêtre, aux couches et aux compteurs techniques."""
    def dump(service, *args):
        return safe(lambda: adb('shell', 'dumpsys', service, *args, timeout=12), '')

    window = dump('window', 'windows')
    focus = [line.strip()[:220] for line in window.splitlines() if 'mCurrentFocus=' in line or 'mFocusedApp=' in line]
    layers = []
    current = None
    for line in dump('SurfaceFlinger').splitlines():
        if re.match(r'^\s*[+-]\s*(?:Layer|Buffer)', line):
            current = None
            if package in line:
                current = {'name': line.strip()[:230], 'state': []}
                layers.append(current)
        if current is not None and len(current['state']) < 24 and re.search(r'\b(?:z|alpha|flags|activeBuffer|size|crop|transform|visibleRegion|layerStack|transparentRegion|contentDirty)\s*[=:]', line, re.I):
            current['state'].append(line.strip()[:370])
    names = [l for l in dump('SurfaceFlinger', '--list').splitlines() if package in l][:20]
    pid = safe(lambda: adb('shell', 'pidof', package, timeout=5), '')
    # Certains appareils exposent les codecs OMX seulement dans media.player ou dans logcat.
    codec_data = {}
    for service in ['media.codec', 'media.player']:
        raw = dump(service)
        lines = [l.strip()[:220] for l in raw.splitlines() if len(l)<240 and re.search(r'\b(?:OMX\.[\w.]+|ACodec|MediaCodec|frames? (?:rendered|dropped|decoded)|numFrames|video/avc|audio/mp4a-latm)\b', l, re.I) and '://' not in l]
        codec_data[service] = {'characters': len(raw), 'known_lines': lines[:80]}
    tags = ['ACodec:V', 'OMXClient:V', 'MediaCodec:V', 'SurfaceUtils:V', 'ExoPlayerImpl:I', 'SevenMotionFeed:V', '*:S']
    raw = safe(lambda: adb('logcat', '-d', '-t', '2000', '-v', 'threadtime', *tags, timeout=14), '')
    app_events = [l[:300] for l in raw.splitlines() if pid.isdigit() and len(l.split())>3 and l.split()[2]==pid and '://' not in l and re.search(r'OMX\.|codec|render|surface|output|buffer|Init |Release',l,re.I)]
    return {'foreground':focus,'package_pid':pid,'layer_names':names,'layers':layers[:18],'codecs':codec_data,'app_codec_events':app_events[-100:]}


def calibrated_pixels(image):
    """Le panneau hôte peut rester en paysage alors que la fenêtre Android est en portrait."""
    pixels = image.convert('RGB')
    markers = {str(a): witness(pixels.rotate(a, expand=True)) for a in (0, 90, 180, 270)}
    small = pixels.resize((80, 80)); count = 6400
    dark = sum(max(rgb) < 30 for rgb in small.getdata())
    return {'size': list(pixels.size), 'orientation_markers': markers, 'dark30_percent': round(100*dark/count,1)}


def run_native(fixture, frame, emit, out):
    # Arrêter le lecteur LAB pour mesurer la référence indépendamment sur le même AVD.
    adb('shell', 'am', 'force-stop', PACKAGE)
    adb('shell', 'settings', 'put', 'system', 'user_rotation', '0')
    adb('emu', 'sensor', 'set', 'acceleration', '0:9.78:0.81')
    time.sleep(2)
    for index, channel in enumerate('AB'):
        # Terminer l'activité de référence précédente sans arrêter l'instrumentation dans le driver.
        if index: adb('shell', 'input', 'keyevent', '4')
        first_request=len(fixture.events)
        component=DRIVER+'/.SurfaceControlActivity'
        adb('shell','am','start','-n',component,'--es','channel',channel)
        target=Path(out)/('native-control-'+channel);target.mkdir(exist_ok=True)
        started=time.monotonic(); samples=[]; last=None; moving=None; dual=[]; checkpoints=iter((4,11,18)); next_check=next(checkpoints,None)
        while time.monotonic()-started<26:
            im=safe(frame); taken=time.monotonic(); marker=safe(lambda:witness(im)) if im is not None else None
            samples.append({'s':round(taken-started,2),'marker':marker})
            if next_check is not None and taken-started >= next_check:
                checkpoint=next_check; next_check=next(checkpoints,None)
                pair={'at_s':round(taken-started,2)}
                if im is not None:
                    im.save(target/f'console-{checkpoint}.png');pair['console']=calibrated_pixels(im)
                try:
                    png=subprocess.check_output(['adb','exec-out','screencap','-p'],timeout=10)
                    guest=Image.open(io.BytesIO(png)).convert('RGB');guest.save(target/f'android-{checkpoint}.png');pair['android']=calibrated_pixels(guest)
                except (OSError,ValueError,subprocess.SubprocessError) as err:pair['android_error']=type(err).__name__
                dual.append(pair)
            if marker and marker[0]==channel:
                if moving is None and last and forward(last[1],marker,taken-last[0]):moving=[last[1],marker]
                last=(taken,marker)
            else:last=None
            time.sleep(.35)
        # PixelCopy lit directement la surface de cette seule activité de référence.
        try:layer_probe(DRIVER,'reference-'+channel,out,emit)
        except Exception as err:emit('layer-probe-error',phase='reference-'+channel,detail=str(err)[:300])
        paths=adb('shell','ls','/data/data/'+DRIVER+'/files').splitlines(); pixels=[]
        for name in sorted(paths,key=lambda n:int(n.split('-')[-1].split('.')[0]) if re.fullmatch(r'ref-[AB]-\d+\.png',n) else -1):
            if not re.fullmatch('ref-'+channel+r'-\d+\.png',name):continue
            dest=target/name
            adb('pull','/data/data/'+DRIVER+'/files/'+name,str(dest))
            with Image.open(dest) as img: pixels.append({'sample':name,'marker':witness(img.convert('RGB'))})
        output=safe(lambda:adb('logcat','-d','-s','SevenNativeRef:I','*:S',timeout=10),'')
        response=[{'source':e['source'],'kind':e.get('resource'),'status':e['status']} for e in fixture.events[first_request:] if not e['independent'] and e['source']==channel]
        emit('platform-control',channel=channel,composed_pair=moving,samples=samples,matched_displays=dual,pixel_copy=pixels,server=response[:24],media_events=output.splitlines()[-40:],state=android_state(DRIVER))


def route_labels():
    from labui import tree
    nodes=tree().iter('node');rows=[]
    # Seulement la chaîne synthétique et les commandes publiques du lecteur.
    allowed=re.compile(r'LAB(?:GROUP)?\d{3,5}[AB]?|(?:play|pause|rec|stop|tracks?|audio|fit|subtitles?|screen|cast|send to a tv|back|home|favorites|search|support|add|loading|retry|watch|live|video|tv)\b',re.I)
    for node in nodes:
        if node.get('package')!=PACKAGE:continue
        labels=[s.strip() for k in ('text','content-desc') for s in (node.get(k) or '').splitlines() if allowed.match(s.strip()) and len(s.strip())<100 and '://' not in s]
        if labels:rows.append({'labels':labels,'bounds':node.get('bounds'),'clickable':node.get('clickable')})
    return rows


def layer_probe(package,phase,out,emit):
    if package not in (PACKAGE,DRIVER):raise ValueError('non-laboratory package')
    state=android_state(package)
    if not state['foreground'] or package not in state['foreground'][0]:
        emit('layer-capture-skipped',phase=phase,reason='test activity is not foreground');return
    layers=[]
    for row in state['layers']:
        entries=' '.join(row['state']);z=re.search(r'\bz=\s*(\d+)',entries);buffer=re.search(r'activeBuffer=\[\s*(\d+)x\s*(\d+)',entries)
        if z and buffer and int(buffer[1])>0 and int(buffer[2])>0:layers.append((int(z[1]),int(buffer[1]),int(buffer[2])))
    layers.sort()
    videos=[z for z,w,h in layers if (w,h)==(640,360)]
    emit('layer-geometry',phase=phase,active=layers,route=safe(route_labels,[]) if package==PACKAGE else [],foreground=state['foreground'])
    if len(videos)!=1:return
    video=videos[0];window=layers[-1][0];cover=next((z for z,w,h in layers if video<z<window),window)
    path=adb('shell','pm','path',DRIVER).strip().removeprefix('package:')
    guest='/data/local/tmp/seven-motion-synthetic-layers';target=Path(out)/('layers-'+phase);target.mkdir(exist_ok=True)
    adb('shell','rm','-rf',guest)
    cmd=['adb','shell','CLASSPATH='+path,'app_process','/system/bin','seven.motion.audit.LayerCapture',str(video),str(cover),str(window)]
    proc=subprocess.run(cmd,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=40)
    if proc.returncode:
        emit('layer-capture-error',phase=phase,reason=(proc.stderr+' '+proc.stdout)[-1000:]);return
    measured={}
    for name in ('video','cover','through-cover','window','through-window'):
        marks=[]
        for n in range(3):
            f=name+'-'+str(n)+'.png';dest=target/f;adb('pull',guest+'/'+f,str(dest));
            with Image.open(dest) as im:marks.append(calibrated_pixels(im))
        measured[name]=marks
    emit('layer-frames',phase=phase,z={'video':video,'cover':cover,'window':window},readings=measured)
