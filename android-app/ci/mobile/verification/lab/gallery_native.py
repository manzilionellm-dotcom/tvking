"""Use the installed Gallery's actual controls on a post-reboot guest."""
import csv
import io
import re
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image
from media_fixture import witness

GALLERY='org.fossify.gallery'

def shell(*args,timeout=10):
    return subprocess.run(['adb','shell',*args],capture_output=True,text=True,timeout=timeout).stdout.strip()

def capture(folder):
    for p in folder.glob('*.png'):p.unlink()
    r=subprocess.run(['adb','emu','screenrecord','screenshot',str(folder)],capture_output=True,timeout=6)
    end=time.monotonic()+1.5
    while not r.returncode and b'KO' not in r.stdout and time.monotonic()<end:
        for p in folder.glob('*.png'):
            try:
                with Image.open(p) as im:return im.convert('RGB')
            except OSError:pass
        time.sleep(.06)
    r=subprocess.run(['adb','exec-out','screencap','-p'],capture_output=True,timeout=12,check=True)
    return Image.open(io.BytesIO(r.stdout)).convert('RGB')

def tree():
    try:
        p='/data/local/tmp/7motion-external-gallery.xml'
        r=shell('uiautomator','dump','--compressed',p,timeout=7)
        if 'dumped' not in r.lower():return []
        return list(ET.fromstring(shell('cat',p)).iter('node'))
    except (ValueError,ET.ParseError,OSError,subprocess.SubprocessError):return []

def rect(n):
    a=tuple(map(int,re.findall(r'-?\d+',n.get('bounds',''))))
    return a if len(a)==4 and a[0]<a[2] and a[1]<a[3] else None

def center(b):
    return ((b[0]+b[2])//2,(b[1]+b[3])//2)

def named(ns,resource):
    for n in ns:
        if n.get('package')==GALLERY and n.get('resource-id','').endswith('/'+resource) and rect(n):return n
    return None

def text_tsv(im):
    from PIL import ImageOps
    data=io.BytesIO();im.save(data,format='PNG')
    r=subprocess.run(['tesseract','stdin','stdout','--psm','11','tsv'],input=data.getvalue(),capture_output=True,timeout=8)
    out=[]
    for row in csv.DictReader(r.stdout.decode(errors='replace').splitlines(),delimiter='\t'):
        t=(row.get('text') or '').strip()
        if t:
            x,y,w,h=[int(row[k]) for k in ('left','top','width','height')]
            out.append((t,(x,y,x+w,y+h)))
    return out

def system_dialog(im,ns,events,out):
    visible=[n for n in ns if n.get('package') in ('android','com.android.systemui') and (n.get('text') or n.get('content-desc'))]
    words=' '.join(n.get('text','')+' '+n.get('content-desc','') for n in visible).lower()
    if 'system ui' in words and 'respond' in words:
        hit=next((rect(n) for n in visible if n.get('text','').strip().lower()=='wait' and rect(n)),None)
    else:hit=None
    if not hit:
        # Accept a gesture only when OCR sees a named Android System UI dialogue and Wait.
        tokens=text_tsv(im)
        phrase=' '.join(t for t,b in tokens).lower()
        if 'system ui' in phrase and 'respond' in phrase:
            hit=next((b for t,b in tokens if t.lower()=='wait'),None)
    if not hit:return False
    x,y=center(hit);shell('input','tap',str(x),str(y));events.append('Wait on named Android System UI dialog')
    return True

def marker(im):
    for i in (im,im.transpose(Image.Transpose.ROTATE_90),im.transpose(Image.Transpose.ROTATE_270)):
        m=witness(i)
        if m and m[0]=='A':return m[1]
    return None

def foreground():
    report=shell('dumpsys','activity','activities')
    return any(GALLERY+'/' in ln for ln in report.splitlines() if 'topResumedActivity' in ln or 'mResumedActivity' in ln)

def clock(ns,resource):
    n=named(ns,resource)
    if n is not None:
        t=(n.get('text') or '').strip().split(':')
        if 2<=len(t)<=3 and all(x.isdigit() for x in t):
            total=0
            for s in t:total=total*60+int(s)
            return total
    return None

def seek_control(ns):
    n=named(ns,'video_seekbar')
    if n is not None and n.get('class','').endswith('SeekBar'):return rect(n)

def reveal(ns,im):
    # A touch away from the central play icon toggles the player's chrome.
    for resource in ('video_surface_frame','video_preview','video_holder','video_surface'):
        n=named(ns,resource)
        if n is not None:
            a,b,c,d=rect(n)
            if c-a>im.width*.5:
                shell('input','tap',str(round(a+(c-a)*.24)),str(round(b+(d-b)*.35)));return True
    return False

def pair(folder,limit=9):
    previous=None;until=time.monotonic()+limit
    while time.monotonic()<until:
        im=capture(folder);m=marker(im)
        if m is not None:
            if previous is not None and 0<(m-previous)%256<=120 and foreground():return [previous,m],im
            previous=m
        else:previous=None
        time.sleep(.14)
    return [],None

def store_crop(im,path):
    w,h=im.size
    im.crop((round(w*.03),round(h*.21),round(w*.97),round(h*.78))).save(path)

def public_view(row,dest):
    uri=f'content://media/external/video/media/{row}'
    intent=['-a','android.intent.action.VIEW','-d',uri,'-t','video/mp4']
    handlers=shell('cmd','package','query-activities','--components',*intent)
    player=next((l.strip() for l in handlers.splitlines() if l.strip().startswith(GALLERY+'/')),None)
    if not player:return dict(ok=False,reason='named external gallery unavailable')
    shell('am','force-stop',GALLERY)
    shell('am','start','--grant-read-uri-permission','-n',player,*intent)
    events=[];points=[];touched=None
    from gallery_reopen_qa import preview_play
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        # Allow Android to complete its post-reboot setup. A named System UI
        # Wait button and Gallery playback are distinct subsequent gestures.
        for attempt in range(12):
            im=capture(folder)
            ns=tree()
            if system_dialog(im,ns,events,dest):
                time.sleep(1); continue
            if not foreground():time.sleep(1);continue
            frames,pic=pair(folder,2.3)
            if frames:
                points.append(dict(section='debut',frames=frames,clock_s=clock(ns,'video_curr_time')))
                store_crop(pic,dest/'galerie-debut.png');break
            im=capture(folder)
            if system_dialog(im,ns,events,dest):continue
            target=None
            for rid in ('video_play_outline','video_toggle_play_pause'):
                n=named(ns,rid)
                if n is not None:
                    target=(rid,center(rect(n)));break
            if target is None:
                pos=preview_play(im)
                if pos:target=('visible central triangle',pos)
            if target:
                touched={'resource':target[0],'point':list(target[1])}
                shell('input','tap',str(target[1][0]),str(target[1][1]));events.append('Gallery Play control')
                frames,pic=pair(folder,9)
                if frames:
                    points.append(dict(section='debut',frames=frames,clock_s=clock(ns,'video_curr_time')))
                    store_crop(pic,dest/'galerie-debut.png');break
            elif reveal(ns,im):time.sleep(.2)
        if points:
            for name,fraction in [('milieu',.50),('fin',.96)]:
                obtained=False
                for attempt in range(4):
                    im=capture(folder);ns=tree()
                    if system_dialog(im,ns,events,dest):time.sleep(.6);continue
                    bar=seek_control(ns)
                    if not bar:
                        if reveal(ns,im):time.sleep(.3)
                        continue
                    duration=clock(ns,'video_duration') or 0
                    x=round(bar[0]+(bar[2]-bar[0])*fraction);y=(bar[1]+bar[3])//2
                    shell('input','tap',str(x),str(y));events.append('Gallery native seekbar '+name)
                    time.sleep(.45)
                    shown=tree();position=clock(shown,'video_curr_time')
                    if not duration:duration=clock(shown,'video_duration') or 0
                    frames,pic=pair(folder,7)
                    if position is None:
                        reveal(tree(),capture(folder));time.sleep(.2)
                        position=clock(tree(),'video_curr_time')
                    expected=duration*fraction
                    if frames and duration>540 and position is not None and abs(position-expected)<30:
                        points.append(dict(section=name,frames=frames,clock_s=position,total_s=duration,
                            seek_fraction=fraction,seek_control='Gallery video_seekbar'))
                        store_crop(pic,dest/('galerie-'+name+'.png'));obtained=True;break
                if not obtained:break
        im=capture(folder);store_crop(im,dest/'galerie-etat-final.png')
    return dict(ok=bool(points),all_three=len(points)==3,component=player,viewer=GALLERY,play_touch=touched,
        sections=points,actions=events)
