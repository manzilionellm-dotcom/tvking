"""Contrôle du rendu de la même source dans Android MediaPlayer puis lecture des surfaces."""
import re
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


def run_native(fixture, frame, emit, out):
    # Arrêter le lecteur LAB pour mesurer la référence indépendamment sur le même AVD.
    adb('shell', 'am', 'force-stop', PACKAGE)
    adb('shell', 'settings', 'put', 'system', 'user_rotation', '0')
    for index, channel in enumerate('AB'):
        # Terminer l'activité de référence précédente sans arrêter l'instrumentation dans le driver.
        if index: adb('shell', 'input', 'keyevent', '4')
        first_request=len(fixture.events)
        component=DRIVER+'/.SurfaceControlActivity'
        adb('shell','am','start','-n',component,'--es','channel',channel)
        started=time.monotonic(); samples=[]; last=None; moving=None
        while time.monotonic()-started<26:
            im=safe(frame); taken=time.monotonic(); marker=safe(lambda:witness(im)) if im is not None else None
            samples.append({'s':round(taken-started,2),'marker':marker})
            if marker and marker[0]==channel:
                if moving is None and last and forward(last[1],marker,taken-last[0]):moving=[last[1],marker]
                last=(taken,marker)
            else:last=None
            time.sleep(.35)
        # PixelCopy lit directement la surface de cette seule activité de référence.
        target=Path(out)/('native-control-'+channel);target.mkdir(exist_ok=True)
        paths=adb('shell','ls','/data/data/'+DRIVER+'/files').splitlines(); pixels=[]
        for name in sorted(paths,key=lambda n:int(n.split('-')[-1].split('.')[0]) if re.fullmatch(r'ref-[AB]-\d+\.png',n) else -1):
            if not re.fullmatch('ref-'+channel+r'-\d+\.png',name):continue
            dest=target/name
            adb('pull','/data/data/'+DRIVER+'/files/'+name,str(dest))
            with Image.open(dest) as img: pixels.append({'sample':name,'marker':witness(img.convert('RGB'))})
        output=safe(lambda:adb('logcat','-d','-s','SevenNativeRef:I','*:S',timeout=10),'')
        response=[{'source':e['source'],'kind':e.get('resource'),'status':e['status']} for e in fixture.events[first_request:] if not e['independent'] and e['source']==channel]
        emit('platform-control',channel=channel,composed_pair=moving,samples=samples,pixel_copy=pixels,server=response[:24],media_events=output.splitlines()[-40:],state=android_state(DRIVER))
