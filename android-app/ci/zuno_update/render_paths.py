"""Observe a synthetic color fixture from before launch. Each variant changes one factor."""
import io
import json
import os
from pathlib import Path
import re
import time
from xml.etree import ElementTree as ET
from PIL import Image
from probe_data import adb, shell, dump_bytes, exists, PKG, ROOT

variant = os.environ['LAB_VARIANT']
output = Path('render-proof')
output.mkdir(exist_ok=True)
blackbox = ROOT + '/files/blackbox.log'
old = dump_bytes(blackbox) if exists(blackbox) else b''
def notes():
    if not exists(blackbox):
        return []
    b=dump_bytes(blackbox)
    if b.startswith(old):
        b=b[len(old):]
    return b.decode(errors='replace').splitlines()

def navigate(visited):
    try:
        adb('shell','uiautomator','dump','/sdcard/zuno-nav.xml')
        ui = ET.fromstring(dump_bytes('/sdcard/zuno-nav.xml'))
    except Exception:
        return
    nodes=list(ui.iter('node'))
    def text(n):
        return ' '.join((n.get('text',''),n.get('content-desc',''))).strip().lower()
    def tap(node):
        bounds=list(map(int,re.findall(r'\d+',node.get('bounds',''))))
        if len(bounds)!=4: return False
        x1,y1,x2,y2=bounds
        shell(f'input tap {(x1+x2)//2} {(y1+y2)//2}')
        return True
    if 'live' not in visited:
        for n in nodes:
            if text(n) in ('live','live tv','direct') and tap(n):
                visited.add('live')
                print('Manual navigation: opened Live',flush=True)
                return
    for n in nodes:
        if 'zuno visual proof' in text(n) and tap(n):
            print('Manual navigation: selected the synthetic channel',flush=True)
            visited.add('channel')
            return
    if 'live' in visited and 'remoteOK' not in visited:
        shell('input keyevent KEYCODE_DPAD_CENTER')
        print('Manual navigation: remote OK on Live selection', flush=True)
        visited.add('remoteOK')

def window_probe(elapsed):
    print('Window probe second:', elapsed)
    lines=shell('dumpsys window windows').splitlines()
    print('Focused windows:',[l.strip() for l in lines if re.search('mCurrentFocus|mFocusedApp|mTopFocusedDisplayId',l)][:12])
    blocks=re.split(r'(?=Window #\d+)', '\n'.join(lines))
    for block in blocks:
        b=block.splitlines()
        if not b: continue
        if not any(x in b[0] for x in (PKG, 'Cast', 'MediaRoute', 'IntroductoryOverlay')): continue
        out=[l.strip()[:240] for l in b if re.search('mAttrs|fl=|FLAG_SECURE|mViewVisibility|mHasSurface|mFrame=|mDrawState|isVisible|mObscured|SurfaceShown',l)]
        print('App window attributes:',b[0].strip(),out[:18])
    top=shell('dumpsys activity top')
    reveal=[l.strip()[:240] for l in top.splitlines()
            if re.search(r'\b(?:FlutterView|FlutterSurfaceView|FlutterImageView|SurfaceView|MediaRouteButton|IntroductoryOverlay|FlutterMutatorView)\{',l)]
    print('Flutter/native/route view hierarchy:',reveal[-18:])

def cast_state(tap_background=False):
    try:
        adb('shell','uiautomator','dump','/sdcard/zuno-cast-probe.xml')
        ns=list(ET.fromstring(dump_bytes('/sdcard/zuno-cast-probe.xml')).iter('node'))
        labels=[(n.get('text') or n.get('content-desc') or '',n.get('class',''),n.get('bounds',''),n.get('clickable','')) for n in ns]
        choices=[(txt[:65],cls,bounds,clickable) for txt,cls,bounds,clickable in labels if txt and not re.search(r'http|(?:[0-9a-fA-F]{2}:){4}',txt)]
        print('Synthetic playback UI bounds:',choices[:20])
        if tap_background and any('cast to a tv' in t.lower() for t,_,_,_ in choices):
            r=ns[0].get('bounds','')
            b=list(map(int,re.findall(r'\d+',r)))
            if len(b)==4:
                x,y=(b[0]+b[2])//2,(b[1]+b[3])//2
                shell(f'input tap {x} {y}')
                print('Manual-test tap at display center to dismiss a possible Cast tutorial or show transport controls:',x,y)
    except Exception as e:
        print('UI bounds unavailable:',type(e).__name__)

def layer_stats():
    allstats = shell('dumpsys SurfaceFlinger --timestats -dump')
    rows = []
    for block in re.split(r'(?=layerName\s*=)', allstats):
        first=block.splitlines()[0] if block.splitlines() else ''
        if PKG not in first: continue
        rows.append([l.strip() for l in block.splitlines() if re.search(r'layerName|totalFrames|droppedFrames|averageFPS|missedFrames|presentLatency|lateAcquire',l)][:10])
    return rows
def trace():
    layers=shell('dumpsys SurfaceFlinger --list').splitlines()
    print('ZUNO layer names:', [n for n in layers if PKG in n and ('BLAST' in n or 'SurfaceView' in n)][:25])
    print('SurfaceFlinger measured layers:',layer_stats())
    info=shell('dumpsys SurfaceFlinger')
    # Capture only paragraphs for the product's own Native or Flutter SurfaceViews.
    picked=[]
    for i,line in enumerate(info.splitlines()):
        if PKG in line and ('SurfaceView' in line or 'BLAST' in line) and ('Layer ' in line or 'SurfaceView' in line):
            region=info.splitlines()[i:i+11]
            picked.append([x.strip()[:240] for x in region if re.search(r'SurfaceView|activeBuffer|bounds|crop|visibleRegion|isVisible|composition|transform',x,re.I)][:6])
    print('Layer geometry summaries:',picked[:12])
    procs=shell(f'pidof {PKG}').strip()
    if not re.fullmatch(r'\d+',procs):
        print('ZUNO process no longer present');return
    logs=adb('logcat','-d','--pid='+procs,'-s','CCodec','MediaCodec','SurfaceUtils','ExoPlayerImplInternal','MediaCodecVideoRenderer','ACodec','Surface','BufferQueueProducer').decode(errors='replace')
    filtered=[l.strip() for l in logs.splitlines() if re.search(r'Created component.*avc|setting surface generation|decoder failed|Playback error|same surface|setOutputSurface|error .*surface|abandon|disconnecting from surface',l,re.I)]
    print('Decoder and surface events:',filtered[:45])
    print('ZUNO screen/image events:',[l for l in notes() if re.search(r'\[(SCREEN|IMAGE|PLAYER)\]|repli box',l)][:45])
    print('App foreground:',shell('dumpsys activity activities | grep -E "topResumedActivity|mResumedActivity|ResumedActivity:"')[:300])

def capture():
    assert os.environ['ANDROID_SERIAL']=='emulator-5554' and shell('getprop ro.kernel.qemu')=='1'
    shell('dumpsys SurfaceFlinger --timestats -clear')
    shell('dumpsys SurfaceFlinger --timestats -enable')
    t0 = time.monotonic()
    Path('sampling-ready').touch()
    previous=None
    transitions=[]
    history=[]
    notes_cache=[]
    ui_visits=set()
    last_note=-10
    last_nav=-10
    captured=set()
    topics=set()
    while time.monotonic()-t0 < (85 if variant=='release' else 57):
        elapsed=time.monotonic()-t0
        if elapsed-last_note>=2:
            notes_cache=notes()
            last_note=elapsed
        opened=any('[SCREEN] Lecteur ouvert' in n for n in notes_cache)
        if variant=='manual' and not opened and elapsed>6 and elapsed-last_nav>3:
            navigate(ui_visits)
            last_nav=time.monotonic()-t0
        png=adb('exec-out','screencap','-p')
        image=Image.open(io.BytesIO(png)).convert('RGB')
        pixels=list(image.resize((96,96)).getdata())
        count=lambda i,j: sum(p[i]>130 and p[i]-max(p[1],p[j])>110 for p in pixels)
        red,blue=count(0,2)/len(pixels),count(2,0)/len(pixels)
        color='red' if red>.15 else 'blue' if blue>.15 else 'none'
        elapsed=round(time.monotonic()-t0,2)
        if color!=previous:
            transitions.append([elapsed,color])
            previous=color
        if opened and elapsed>5 and color not in captured:
            # Crop the interior of the synthetic channel only; never store onboarding or account screens.
            w,h=image.size
            image.crop((w*3//8,h*3//8,w*5//8,h*5//8)).resize((168,96)).save(output/('fixture-'+color+'.png'))
            captured.add(color)
        if opened and elapsed >= 8 and 'early' not in topics:
            topics.add('early')
            image.save(output/'synthetic-player-early.png')
            if variant!='release':
                window_probe(elapsed)
        if opened and elapsed>=23 and 'mid' not in topics:
            topics.add('mid')
            image.save(output/'synthetic-player-mid.png')
            if variant!='release':
                window_probe(elapsed)
            if variant=='manual':
                cast_state(tap_background=True)
        if opened and elapsed>=40 and 'late' not in topics:
            topics.add('late')
            image.save(output/'synthetic-player-late.png')
            if variant!='release':
                window_probe(elapsed)
        history.append({'s':elapsed,'red':round(red,3),'blue':round(blue,3),'width':image.width,'height':image.height,'playerOpened':opened})
        time.sleep(.24)
    print('Screen dimensions:',sorted({(r['width'],r['height']) for r in history}))
    print('Screen colour transitions, seconds from before activity launch:',transitions)
    print('Peak red/blue fractions (whole display):',max(x['red'] for x in history),max(x['blue'] for x in history))
    server=Path('fixture-server.txt').read_text()
    fetched=len(set(re.findall(r'GET /segment-(\d+)\.ts .*?" 200',server)))
    print('Distinct controlled fixture segments:',fetched)
    # Save observations before collecting optional, potentially slow post-playback diagnostics.
    (output/'timeline.json').write_text(json.dumps({'variant':variant,'events':transitions,'observations':history,'controlledSegments':fetched}))
    if variant=='release':
        foreground=shell('dumpsys activity activities | grep -E "topResumedActivity|mResumedActivity|ResumedActivity:"')
        route_samples=[row for row in history if row['playerOpened']]
        visually_playing=[row for row in route_samples if max(row['red'], row['blue'])>=.65]
        after_first=[row for row in route_samples if visually_playing and row['s']>=visually_playing[0]['s']]
        first=visually_playing[0]['s'] if visually_playing else None
        later_colors={idx for row in visually_playing if row['s']>=36 for idx in ('red','blue') if row[idx]>=.65}
        print('Signed release fixture first full-screen color, seconds from prelaunch:',first)
        print('Color-bearing samples from first image to end:',len(visually_playing),'of',len(after_first))
        print('Later full-screen colors:',sorted(later_colors),'app foreground:',PKG in foreground)
        print('Signed release image and reconnect events:',[line for line in notes() if re.search(r'\[(IMAGE|PLAYER)\]',line)][:25])
        if visually_playing and later_colors=={'red','blue'} and fetched>=2 and PKG in foreground:
            return True
    trace()
    cast_state(tap_background=False)
    if variant=='release':
        return False
    # Distinguish sustained actual video from a briefly successful first frame or preview.
    before={c for t,c in transitions if c!='none'}
    after={'red' if r['red']>.15 else 'blue' if r['blue']>.15 else 'none' for r in history if r['s']>=36 and r['playerOpened']}
    print('Full-screen route recorded:', any(r['playerOpened'] for r in history),'colors observed after 36 seconds:', sorted(after))
    return before=={'red','blue'} and {'red','blue'}.issubset(after) and fetched>=2

if __name__=='__main__':
    raise SystemExit(0 if capture() else 1)
