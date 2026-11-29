"""Observer dès le geste les écrans noirs et la composition des deux véritables HLS 1080p."""
import io
import json
import re
import subprocess
import threading
import time
from pathlib import Path

from PIL import Image
from media_fixture import witness
from probe35 import command

now=time.monotonic
camera=None
iteration=0
logs=None
envs=None


def save_event(target,**values):
    with (target/'clock.jsonl').open('a') as f:f.write(json.dumps(values)+'\n')


def launch_clock(start,config):
    global camera
    destination=envs['out']/('opening-%d'%iteration);destination.mkdir(exist_ok=True)
    selected_request=len(envs['fixture'].events)
    camera=threading.Thread(target=observe,args=(start,destination,selected_request,config),daemon=True);camera.start()


def observe(start,out,offset,title):
    pkg=envs['PACKAGE'];stop=threading.Event();sample_id=0
    def state():
        for due in (.7,3.,7.,12.,20.,32.,45.,55.):
            if stop.wait(max(0,start+due-now())):break
            stamp=now()-start
            window=command('shell','dumpsys','window').decode(errors='replace')
            foreground=[v[:245] for v in window.splitlines() if 'mCurrentFocus=' in v or 'mFocusedApp=' in v]
            hwc=command('shell','dumpsys','SurfaceFlinger','--hwclayers').decode(errors='replace')
            layers=[v.strip()[:350] for v in hwc.splitlines() if v.strip() and '----' not in v]
            active=command('shell','dumpsys','activity','top').decode(errors='replace')
            android=[v.strip()[:300] for v in active.splitlines() if re.search(r'android.view.SurfaceView\{|FlutterImageView\{|FlutterMutatorView\{|FlutterSurfaceView\{',v)]
            pid=command('shell','pidof',pkg).decode().strip()
            if pid.isdecimal():
                x=command('logcat','-d','-t','1600','--pid='+pid,'-v','time').decode(errors='replace')
                logs=[v[:340] for v in x.splitlines() if '://' not in v and re.search(r'ExoPlayerImpl.*(?:Init |Release )|firstFrame|decoder.*Created output|first [A-Za-z ]*frame|rendering start|surface.*disconnect|SurfaceUtils.*connect|CCodec.*allocate\(',v,re.I)]
            else:logs=[]
            snap={'actual_s':round(stamp,3),'finished_s':round(now()-start,3),'focus':foreground,'pid':pid,'hwc':layers,'views':android,'render_log':logs[-65:]}
            (out/('surface-%02d.json'%int(due))).write_text(json.dumps(snap,indent=2))
    def source_control():
        for due in (1.,8.,16.,30.,42.,55.):
            if stop.wait(max(0,start+due-now())):break
            t=now()
            try:
                raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-user_agent','Independent7Motion','-i','http://127.0.0.1:18749/A/live.m3u8?entry=0','-frames:v','2','-vf','scale=480:270','-pix_fmt','rgb24','-threads','1','-f','rawvideo','pipe:1'],stderr=subprocess.DEVNULL,timeout=12)
                step=480*270*3;marks=[witness(Image.frombytes('RGB',(480,270),raw[i:i+step])) for i in range(0,len(raw)-step+1,step)]
            except (OSError,ValueError,subprocess.SubprocessError):marks=[]
            save_event(out,kind='peer',start_s=round(t-start,3),done_s=round(now()-start,3),markers=marks)
    inspector=threading.Thread(target=state,daemon=True);inspector.start()
    peer=threading.Thread(target=source_control,daemon=True);peer.start()
    previous=None;first_motion=None;latest=0;missing=0;marks=0;black=0;last_picture=-3;last_sample=None
    try:
        while now()-start<58:
            sample_at=now()
            try:
                im=Image.open(io.BytesIO(command('exec-out','screencap','-p'))).convert('RGB');mark=witness(im)
                w,h=im.size;center=im.crop((3*w//8,3*h//8,5*w//8,5*h//8)).resize((48,48))
                dark=round(sum(max(rgb)<16 for rgb in center.getdata())/(48*48),3)
                instant=now()-start;moving=bool(mark and mark[0]=='A' and previous and previous[0]=='A' and 0<(mark[1]-previous[1])%256<=min(240,16*1.6*(instant-latest)+12))
                if moving and first_motion is None:first_motion=round(instant,3)
                if mark and mark[0]=='A':marks+=1
                if dark>=.95:black+=1
                if instant-last_picture>=2 or (dark>=.95)!=(last_sample is not None and last_sample>=.95):
                    im.thumbnail((540,960));im.save(out/('screen-%05d.png'%int(instant*100)));last_picture=instant
                last_sample=dark
                save_event(out,kind='screen',receipt_s=round(instant,3),sample_started_s=round(sample_at-start,3),optical=mark,near_black_fraction=dark,advance=moving)
                latest=instant;previous=mark
            except (ValueError,OSError):missing+=1
            sample_id+=1;time.sleep(max(0,.6-(now()-sample_at)))
    finally:
        stop.set();inspector.join(20);peer.join(15)
    events=envs['fixture'].events[offset:];media=[e for e in events if e.get('source')=='A' and not e.get('independent') and e['t']>=start]
    net=[{'offset_ms':round(1000*(e.get('headers_sent',e['t'])-start)),**{k:e.get(k) for k in ('status','resource','sequence')}} for e in media]
    (out/'requests.json').write_text(json.dumps(net,indent=2))
    envs['emit']('opening-optical-clock',trial=iteration,input=title,frames=sample_id,missing=missing,identified_A=marks,black=black,first_two_A_s=first_motion,
                 first_http_headers_ms=net[0]['offset_ms'] if net else None,first_A_tone_ms=envs['sound'].first('A',start),audio_status=envs['sound'].status())


def sequence(e,row):
    global envs,iteration,camera
    envs=e
    from labui import launch,open_fixture_group
    for idx in range(3):
        iteration=idx+1;camera=None
        if idx:
            e['adb']('shell','am','force-stop',e['PACKAGE']);launch()
            try:row=open_fixture_group('LABGROUP000',r'LAB00000A')
            except Exception as ex:
                e['emit']('render-trial-not-started',trial=iteration,reason=type(ex).__name__);continue
        if row is None:
            e['emit']('render-trial-not-started',trial=iteration,reason='no synthetic target');continue
        e['import_list']=lambda count:row
        try:e['open_first']()
        except Exception as exc:e['emit']('optical-routine-status',trial=iteration,error=type(exc).__name__)
        if camera is not None:camera.join(115)
