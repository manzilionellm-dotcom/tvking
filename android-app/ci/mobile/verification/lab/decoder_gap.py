"""Correlate exact 7 MOTION output, dimmed test-pattern motion, Media3, source segments and audio."""
import collections,hashlib,io,json,re,shlex,subprocess,threading,time
from pathlib import Path
from PIL import Image,ImageStat
from xml.etree.ElementTree import ParseError
from labui import adb,PACKAGE,tree
from catalog_view import caption
from media_fixture import witness
now=time.monotonic
def safe(fn,default=None):
    try:return fn()
    except (OSError,ValueError,RuntimeError,ParseError,subprocess.SubprocessError):return default
def clocks():
    best={}
    for kind,args in [('epoch',('date','+%s.%N')),('boot',('cat','/proc/uptime'))]:
        rows=[]
        for _ in range(4):
            t=now();raw=adb('shell',*args,timeout=4);e=now()
            try:value=float(raw.split()[0])
            except ValueError:continue
            rows.append((e-t,(e+t)/2-value))
        if rows:
            span,off=min(rows);best[kind]=dict(offset=off,uncertainty_ms=round(span*500))
    return best
def decoded(img):
    visible=witness(img)
    sm=img.copy();sm.thumbnail((300,300))
    data=list(sm.convert('RGB').getdata())
    levels=dict(black16_pct=round(100*sum(max(v)<16 for v in data)/len(data),1),
        dark40_pct=round(100*sum(max(v)<40 for v in data)/len(data),1),
        dim_red_pct=round(100*sum(12<=r<=65 and g<r*.36 and b<r*.36 for r,g,b in data)/len(data),1),
        dim_blue_pct=round(100*sum(12<=b<=65 and g<b*.36 and r<b*.36 for r,g,b in data)/len(data),1))
    dim=None;gain=None
    if visible is None:
        for f in (8,4,2,12):
            d=witness(img.point([min(255,i*f) for i in range(256)]*3))
            if d:dim=d;gain=f;break
    return dict(visible=visible,dim=dim,gain=gain,**levels)
def source(root):
    result={}
    for ch in 'AB':
        clip=Path(root)/(ch+'.mp4')
        data=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-skip_frame','nokey','-show_entries','frame=best_effort_timestamp_time,key_frame,pict_type','-of','json',str(clip)],timeout=15))
        keys=[float(x['best_effort_timestamp_time']) for x in data['frames'] if x['key_frame']==1]
        files=sorted((Path(root)/ch).glob('*.ts'))[-4:];segments=[]
        for f in files:
            raw=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','packet=pts_time,flags','-of','csv=p=0',str(f)],capture_output=True,text=True,timeout=5)
            rows=[l.split(',') for l in raw.stdout.splitlines() if re.match(r'^\d',l)]
            if rows:
                packet=subprocess.check_output(['ffmpeg','-v','error','-i',str(f),'-map','0:v:0','-frames:v','1','-c:v','copy','-bsf:v','h264_mp4toannexb','-f','h264','pipe:1'],timeout=5)
                units=[n[0]&31 for n in re.split(b'\x00\x00(?:\x00)?\x01',packet) if n]
                first_vcl=next((n for n in units if n in (1,2,3,4,5)),None)
                segments.append(dict(seq=int(f.stem),packets=len(rows),first_key='K' in rows[0][1],
                    first_vcl_nal=first_vcl,first_picture_is_idr=first_vcl==5,first_pts_s=float(rows[0][0])))
        result[ch]=dict(clip_sha256=hashlib.sha256(clip.read_bytes()).hexdigest(),keyframes_s=keys,
            max_gop_s=max((b-a for a,b in zip(keys,keys[1:])),default=None),transport_segments=segments)
    return result
def native_events(pid,clock,started,ended):
    lines=adb('logcat','-d','-t','3800','-v','epoch','--pid='+pid,'-s','SevenMotionFeed:I','MediaCodec:I','CCodec:I','SurfaceUtils:I','ExoPlayerImpl:I',timeout=10)
    rows=[]
    for line in lines.splitlines():
        stamp=re.match(r'^\s*(\d+\.\d+)',line)
        if not stamp or 'epoch' not in clock:continue
        event=float(stamp[1])+clock['epoch']['offset']
        if not started-1<=event<=ended+.5:continue
        named=re.search(r'firstFrameAfterSwipeMs=(\d+)',line)
        if named:rows.append(dict(stage='onRenderedFirstFrame',native_since_recognized_swipe_ms=int(named[1]),host_relative_ms=round(1000*(event-started))));continue
        for pattern,stage in [('allocate\\(','codec-allocate'),('connectToSurface|connecting to surface','connect-surface'),('disconnecting from surface','disconnect-surface'),('Init ','media3-init'),('Release ','media3-release')]:
            if re.search(pattern,line):
                component=re.search(r'\b(?:c2|OMX)\.[A-Za-z0-9_.-]+',line)
                rows.append(dict(stage=stage,component=component[0] if component else None,host_relative_ms=round(1000*(event-started))));break
    return rows
def surfaces(clock,started,ended):
    if 'boot' not in clock:return []
    names=adb('shell','dumpsys','SurfaceFlinger','--list',timeout=8).splitlines()
    candidates=[n for n in names if PACKAGE in n and ('SurfaceView' in n or 'BLAST' in n)][:8]
    out=[]
    for name in candidates:
        raw=adb('shell','dumpsys','SurfaceFlinger','--latency',shlex.quote(name),timeout=6)
        vals=[]
        for line in raw.splitlines():
            cells=line.split()
            if len(cells)!=3 or not all(i.isdecimal() for i in cells):continue
            value=int(cells[1])/1e9+clock['boot']['offset']
            if started<=value<=ended:vals.append(round(1000*(value-started)))
        out.append(dict(layer_hash=hashlib.sha256(name.encode()).hexdigest()[:10],contains_surfaceview='SurfaceView' in name,
            actual_presents_ms=vals))
    return out
def status_ui():
    def allow(text):
        return re.fullmatch(r'lab\d{5}[ab]|loading|reconnecting|retry|try again|pause|play|stop|rec',text.strip(),re.I)
    return sorted({q.strip() for n in tree().iter('node')if n.get('package')==PACKAGE for q in caption(n).splitlines() if allow(q)})
def calibrate_source(root):
    observations=[]
    for programme in ('A','B'):
        for seek in (.6,1.2):
            raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-threads','1','-ss',str(seek),'-i',str(Path(root)/(programme+'.mp4')),'-frames:v','1','-threads','1','-f','image2pipe','-c:v','png','pipe:1'],timeout=10)
            img=Image.open(io.BytesIO(raw)).convert('RGB')
            ref=decoded(img)['visible'];low=decoded(img.point([round(.12*i)for i in range(256)]*3))
            observations.append(dict(programme=programme,seek_s=seek,full=ref,dim=low['dim'],direct_without_gain=low['visible'],
                matched=bool(ref and ref[0]==programme and low['visible'] is None and low['dim']==ref)))
    return observations

def run(open_first,screenshot,optical,emit,fixture,sound):
    emit('idr-source',clips=source(fixture.root))
    emit('source-attenuation-calibration',attenuation=.12,rows=calibrate_source(fixture.root))
    open_first()
    pid=adb('shell','pidof',PACKAGE,timeout=5).strip()
    if not pid.isdecimal():raise RuntimeError('activity process unavailable')
    for trial in range(5):
        before=screenshot();initial=decoded(before)
        mark=initial['visible'] or initial['dim'];width,height=before.size
        if trial==0 and initial['visible']:
            calibrated=decoded(before.point([round(.12*i)for i in range(256)]*3))
            emit('attenuation-calibration',input_marker=initial['visible'],attenuation=.12,measured=calibrated)
        if not mark:
            baseline=optical('A',now(),7)
            if baseline.get('ok'):mark=('A',baseline['second_frame'])
        cause='visible-counter' if mark else None
        if not mark:
            tones=sound.since(now()-2.4)
            recent=[e for e in fixture.events if not e['independent'] and e.get('resource')=='segment' and e['t']>=now()-7 and e.get('body_completed',True)]
            audible=[ch for ch in ('A','B') if tones.get(ch,0)>=2 and tones.get('B' if ch=='A' else 'A',0)==0 and any(e['source']==ch for e in recent)]
            if len(audible)==1:
                mark=(audible[0],None);cause='tone-and-consumed-source-without-visible-origin'
            else:
                emit('decoder-gap-unavailable',trial=trial,initial=initial,ui=safe(status_ui),tones=tones,consumed_entries=[e['lab_entry']for e in recent])
                continue
        expected='B' if mark[0]=='A' else 'A';direction=1 if expected=='B' else -1
        y1,y2=(.86,.13) if direction==1 else (.13,.86)
        coords=[round(width*.42),round(height*y1),round(width*.42),round(height*y2)]
        clock=clocks();first=len(fixture.events);started=now()
        adb('shell','input','touchscreen','swipe',*map(str,coords),'240');released=now()
        capture=[];tap_time=None;first_regular=None;dark_seen=None
        while now()-started<22:
            read=now();raw=screenshot();frame=decoded(raw);t=now();times=round((t-started)*1000)
            if not capture or (times//2000!=capture[-1]['ms']//2000):
                thumb=raw.convert('RGB');thumb.thumbnail((240,360));thumb.save(Path(__import__('sys').argv[2])/f'diagnostic-{trial}-{times}.png')
            frame.update(ms=times,begin_ms=round((read-started)*1000));capture.append(frame)
            if frame['visible'] and frame['visible'][0]==expected:
                if first_regular is None:first_regular=t
                if t-first_regular>2:break
            if frame['dim'] and frame['dim'][0]==expected and dark_seen is None:dark_seen=t
            if trial in (2,4) and tap_time is None and first_regular is None and ((dark_seen and t-dark_seen>=.9) or (t-started>5 and sound.first(expected,started) is not None)):
                tap_time=round(1000*(now()-started))
                adb('shell','input','tap',str(round(width*.23)),str(round(height*.39)))
        ended=now()
        ev=[e for e in fixture.events[first:] if not e['independent'] and e['source'] in ('A','B') and started<=e['t']<=ended]
        net=[dict(source=e['source'],resource=e.get('resource'),entry=e.get('lab_entry'),session=e.get('session'),sequence=e.get('sequence'),
            req_ms=round(1000*(e['t']-started)),headers_ms=round(1000*(e['headers_sent']-started)),finished_ms=round(1000*(e['end']-started)),http=e['status'],body_completed=e.get('body_completed',True))for e in ev]
        emit('decoder-gap',trial=trial,previous=mark,origin_method=cause,adb_input_duration_ms=round(1000*(released-started)),expected=expected,input=coords,screen=[width,height],clock=clock,tap_intervention_ms=tap_time,
            native=safe(lambda:native_events(pid,clock,started,ended),[]),surface=safe(lambda:surfaces(clock,started,ended),[]),
            digital_audio_ms=sound.first(expected,started),tones=sound.since(started),ui=safe(status_ui),optical=capture,network=net)
