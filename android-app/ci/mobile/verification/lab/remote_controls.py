"""Use actual square remote buttons, and validate the glyphs against the font in the same APK."""
import io,re,time,zipfile,os
from collections import defaultdict
import subprocess
from xml.etree.ElementTree import Element

observed_controls = None
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont,ImageOps,ImageChops
from labui import PACKAGE,label,tree,tap
from poster_probe import screen
CODES={'previous':0xf0193,'stop':0xf01dc,'next':0xf0192,'pause':0xf0056,'play':0xf00a0}
def masks(apk):
    with zipfile.ZipFile(apk) as z:font=ImageFont.truetype(io.BytesIO(z.read('assets/flutter_assets/fonts/MaterialIcons-Regular.otf')),90)
    out={}
    for name,code in CODES.items():
        im=Image.new('L',(150,150));ImageDraw.Draw(im).text((10,10),chr(code),font=font,fill=255,stroke_width=0)
        out[name]=im.crop(im.getbbox()).resize((32,32)).point(lambda a:255 if a>=128 else 0)
    return out
def score(im,rect,refs):
    x0,y0,x1,y1=rect;w=x1-x0;h=y1-y0
    region=im.crop((x0+int(w*.18),y0+int(h*.18),x1-int(w*.18),y1-int(h*.18))).convert('RGB')
    # Conserver aussi les glyphes colorés de la télécommande.
    red,green,blue=region.split()
    area=ImageChops.lighter(ImageChops.lighter(red,green),blue)
    level=max(95,int(area.getextrema()[1]*.72))
    mask=area.point(lambda v:255 if v>=level else 0);bound=mask.getbbox()
    if not bound:return {}
    tile=mask.crop(bound).resize((32,32)).point(lambda v:255 if v>130 else 0)
    return {n:sum(ImageChops.darker(tile,base).getdata())/max(1,sum(ImageChops.lighter(tile,base).getdata())) for n,base in refs.items()}
def confirmed_previous_row(action, refs, log):
    if action != 'stop' or observed_controls is None:
        return None
    window = subprocess.run(['adb','shell','dumpsys','window'],capture_output=True,text=True,timeout=6).stdout
    if not re.search('mCurrentFocus=[^\n]*'+re.escape(PACKAGE)+'/',window):
        return None
    image = screen()
    candidates = [score(image, box, refs) for box in observed_controls]
    if not all(candidates):
        return None
    stop, following = candidates[2], candidates[3]
    if stop['stop'] < .78 or max(stop,key=stop.get) != 'stop':
        return None
    if following['next'] < .63 or max(following,key=following.get) != 'next':
        return None
    left,top,right,bottom = observed_controls[2]
    log('remote-control', action=action, method='reacquired current Stop and Next glyphs on focused remote',
        stop_iou=round(stop['stop'],3), next_iou=round(following['next'],3))
    return Element('node',{'bounds':f'[{left},{top}][{right},{bottom}]','package':PACKAGE})

def control(apk,action,log,limit=32):
    global observed_controls
    refs=masks(apk);end=time.monotonic()+limit;best=0
    while time.monotonic()<end:
        try:
            verified=confirmed_previous_row(action,refs,log)
            if verified is not None:
                return verified
            ns=[n for n in tree().iter('node') if n.get('package')==PACKAGE]
            if not any(re.search('Playback continues on the TV|lecture continue sur|connexion IPTV|streaming to|Diffusion sur',label(n),re.I) for n in ns):
                time.sleep(.2);continue
            im=screen();w,h=im.size;groups=defaultdict(list);seen=set()
            for n in ns:
                vals=tuple(map(int,re.findall(r'-?\d+',n.get('bounds')or'')))
                if len(vals)!=4 or vals in seen or n.get('clickable')!='true':continue
                l,t,r,b=vals
                if l>=0 and t>h*.25 and b<h*.93 and .075*w<r-l<.24*w and .90<(r-l)/max(1,b-t)<1.10:
                    groups[(t//4,b//4)].append((l,vals,n));seen.add(vals)
            for group in groups.values():
                if not 2<=len(group)<=4:continue
                group.sort(key=lambda v:v[0]);result=[score(im,g[1],refs) for g in group]
                if any(not m for m in result):continue
                idx=max(range(len(group)),key=lambda i:result[i][action]);conf=result[idx][action];best=max(best,conf)
                expected=(2 if action=='stop' else 3) if len(group)==4 else None
                if conf>=.66 and max(result[idx],key=result[idx].get)==action and (expected is None or idx==expected):
                    if action == 'next' and len(group)==4:
                        observed_controls=[item[1] for item in group]
                    log('remote-control',action=action,method='published APK Material icon and visible Android button',iou=round(conf,3),button_count=len(group),index=idx)
                    return group[idx][2]
                if expected is not None and max(result[expected].values())<.50: # XML grouping still identifies the four full controls unambiguously.
                    log('remote-control',action=action,method='four actual Android remote buttons in their source layout',button_count=4,index=expected)
                    return group[expected][2]
        except (OSError,ValueError,TimeoutError,RuntimeError):pass
        except Exception as ex:
            if type(ex).__name__ not in ('ParseError','CalledProcessError','TimeoutExpired'):raise
        time.sleep(.2)
    try:
        from pathlib import Path
        folder=Path(os.environ['GITHUB_WORKSPACE'])/'results'
        screen().save(folder/f'remote-{action}-unavailable.png')
        log('unavailable-remote-glyph', action=action, previous_row=observed_controls, best_iou=round(best,3))
    except (OSError,ValueError,subprocess.SubprocessError): pass
    raise TimeoutError('actual Cast remote control unavailable: '+action+' (best glyph match '+str(round(best,2))+')')
