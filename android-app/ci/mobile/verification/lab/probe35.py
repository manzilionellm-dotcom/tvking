"""Comparer le rendu final, les couches Android et un deuxième lecteur de la même mire."""
import hashlib
import io
import json
import re
import shlex
import subprocess
import time
from pathlib import Path

from PIL import Image

DRIVER='seven.motion.audit'


def command(*args,timeout=13):
    try:
        p=subprocess.run(['adb',*args],timeout=timeout,capture_output=True)
        return p.stdout if p.returncode==0 else b''
    except (OSError,subprocess.SubprocessError):return b''


def state(target,pkg,out):
    def dump(*cmd):return command('shell','dumpsys',*cmd).decode(errors='replace')
    def rows(data,expr,limit):
        return [l.strip()[:700] for l in data.splitlines() if '://' not in l and re.search(expr,l,re.I)][:limit]
    pid=command('shell','pidof',pkg).decode().strip().split()
    active=rows(dump('window','windows'),r'mCurrentFocus|mFocusedApp',6)
    frontend=dump('SurfaceFlinger','--frontend')
    native_views=rows(dump('activity','top'),r'FlutterView|FlutterSurfaceView|FlutterImageView|FlutterMutatorView|TextureView|SurfaceView|ExoPlayer|AspectRatioFrame|ContentFrameLayout',140)
    layers=[v for v in dump('SurfaceFlinger','--list').splitlines() if pkg in v][:50]
    frame_times={}
    for name in [n for n in layers if 'BLAST' in n or 'SurfaceView' in n][:16]:
        sample=dump('SurfaceFlinger','--latency',shlex.quote(name))
        triplets=[list(map(int,v.split())) for v in sample.splitlines() if re.fullmatch(r'\s*\d+\s+\d+\s+\d+\s*',v) and all(0<x<2**63-1 for x in map(int,v.split()))]
        frame_times[name]={'valid_samples':len(triplets),'last_eight':triplets[-8:]}
    evidence={'target':target,'package':pkg,'pid':pid,'focus':active,'android_views':native_views,
              'surface_names':layers,'frame_clock':frame_times,'hwc':rows(dump('SurfaceFlinger','--hwclayers'),'.',220),
              'frontend':rows(frontend,r'BLAST|SurfaceView|FlutterSurface|OutputLayer|visibleRegion|bufferId|frameNumber|hiddenBy|zOrder',360),
              'codecs':rows(dump('media.resource_manager'),r'codec|video/|audio/|PID|graphic',100),
              'metrics':rows(dump('media.metrics'),r'android.media.(?:mediacodec|codec)|frames[-_a-z]*[=:]|video/avc',120)}
    if pid:
        raw=command('logcat','-d','-t','4000','--pid='+pid[0],'-v','tag').decode(errors='replace')
        evidence['media_log']=rows(raw,r'ExoPlayerImpl|MediaCodec|CCodec|SurfaceUtils|first [a-z]*frame|SevenMotionFeed|SevenNativeRef|rendering|SurfaceView|bufferqueue',350)
    proto=command('exec-out','dumpsys','--proto','SurfaceFlinger')
    if len(proto)>100 and b'layer' not in proto[:10].lower() and b'\x00' in proto[:150]:
        (out/(target+'.winscope')).write_bytes(proto)
        evidence['sf_binary_bytes']=len(proto)
    (out/(target+'-state.json')).write_text(json.dumps(evidence,indent=2))
    return evidence


def picture(image, witness):
    w,h=image.size
    area=image.crop((3*w//8,3*h//8,5*w//8,5*h//8)).convert('RGB').resize((48,48))
    return dict(viewport=[w,h],centre_black_fraction=round(sum(max(p)<16 for p in area.getdata())/(48*48),3),
                counters={str(a):witness(image.rotate(a,expand=True)) for a in (0,90,180,270)})


def run(env,opening):
    pkg=env['PACKAGE'];out=env['out']/'composed-traces';out.mkdir(exist_ok=True)
    fixture=env['fixture'];emit=env['emit'];witness=env['witness'];show=env['display'].sample
    def record(stage,package,channel,duration=15):
        start=time.monotonic();all_samples=[]
        for i,offset in enumerate((0.,2.,5.,8.,duration)):
            time.sleep(max(0,start+offset-time.monotonic()))
            pair={}
            try:
                image=show();image.save(out/f'{stage}-host-{i}.png');pair['host']=picture(image,witness)
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as err:pair['host_error']=type(err).__name__
            try:
                buf=command('exec-out','screencap','-p')
                im=Image.open(io.BytesIO(buf)).convert('RGB');im.save(out/f'{stage}-guest-{i}.png');pair['guest']=picture(im,witness)
            except (OSError,ValueError) as err:pair['guest_error']=type(err).__name__
            all_samples.append(dict(s=round(time.monotonic()-start,3),**pair))
        data=state(stage,package,out)
        http=[{k:x.get(k) for k in ('source','resource','status','t','headers_sent','sequence','independent')} for x in fixture.events if x['t']>=start]
        emit('render-diagnosis',phase=stage,expected=channel,foreground=data['focus'],view_events=all_samples,http=http[:55],
             tone_from_phase_start_ms=env['safe_observation'](lambda:env['sound'].first(channel,start)))
        return all_samples
    emit('opening-result',passed=opening)
    def route(stage):
        try:
            nodes=env['tree']().iter('node')
            keep=[]
            for n in nodes:
                if n.get('package')!=pkg:continue
                for attr in ('text','content-desc'):
                    title=n.get(attr,'')[:150]
                    for value in title.splitlines():
                        if re.fullmatch(r'(?:LAB(?:GROUP)?\d{3,5}[AB]?|Tracks|Live|Pause|REC|Audio|Send to a TV|Screen|Home|Favorites|Search|Add)',value,re.I):
                            keep.append([value,n.get('bounds')])
            emit('route',phase=stage,controls=keep[:80])
        except Exception as err:emit('route-unavailable',phase=stage,reason=type(err).__name__)
    record('target-A',pkg,'A');route('A')
    w,h=show().size;command('shell','input','tap',str(round(w*.46)),str(round(h*.50)));time.sleep(.45)
    record('target-A-tapped',pkg,'A',10);route('A-tap')
    command('shell','input','swipe',str(round(w*.44)),str(round(h*.83)),str(round(w*.44)),str(round(h*.17)),'265')
    record('target-B',pkg,'B');route('B')
    for letter in 'AB':
        url='http://127.0.0.1:18749/'+letter+'/live.m3u8?entry='+('0' if letter=='A' else '1')
        try:
            blob=subprocess.check_output(['ffmpeg','-nostdin','-loglevel','error','-user_agent','SevenMotionIndependent','-i',url,'-an','-frames:v','2','-vf','scale=480:270','-pix_fmt','rgb24','-threads','1','-f','rawvideo','pipe:1'],timeout=18,stderr=subprocess.DEVNULL)
            stride=480*270*3
            emit('ffmpeg-control',channel=letter,markers=[witness(Image.frombytes('RGB',(480,270),blob[k:k+stride])) for k in range(0,len(blob)-stride+1,stride)])
        except (subprocess.SubprocessError,OSError) as err:emit('ffmpeg-control-unavailable',channel=letter,error=type(err).__name__)
    command('shell','am','force-stop',pkg)
    for letter in 'AB':
        if letter=='B':
            command('shell','input','keyevent','KEYCODE_BACK');time.sleep(.8)
        command('shell','am','start','-W','-n',DRIVER+'/.SurfaceControlActivity','--es','channel',letter)
        record('control-'+letter,DRIVER,letter,20)
        folder='/data/data/'+DRIVER+'/files'
        files=command('shell','ls',folder).decode().splitlines()
        markers=[]
        for name in sorted(n for n in files if re.fullmatch('ref-'+letter+r'-\d+\.png',n)):
            path=out/name;command('pull',folder+'/'+name,str(path))
            if path.exists():
                with Image.open(path) as im:markers.append([name,witness(im)])
        emit('native-pixelcopy',channel=letter,counters=markers)
