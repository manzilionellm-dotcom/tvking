"""Record the composed emulator display and internal audio around real Android swipes."""
import io,json,os,re,statistics,subprocess,time
from pathlib import Path
from PIL import Image
from audio_probe import AudioProbe
from catalog_view import caption
from labui import PACKAGE,adb,tree,open_fixture_group,accessibility,hit_visible,clear_playback_intros
from media_fixture import witness
from native_capture import MissingCapture
from zap_identity import network_observation

now=time.monotonic

def controls():
    try:
        root=tree()
        safe=set()
        for n in root.iter('node'):
            if n.get('package')!=PACKAGE:continue
            for bit in caption(n).splitlines():
                if re.fullmatch(r'Lab\d{5}[AB]|REC|STOP|NEXT|Previous|Suivant|Précédent|Cast|Play|Pause|Live|Direct|Add to favorites',bit.strip(),re.I):safe.add(bit)
        return sorted(safe)
    except Exception:return None

def host_cmd(args,timeout=8):
    return subprocess.run(args,text=True,capture_output=True,timeout=timeout)

def audio_route():
    def rows(kind):
        p=host_cmd(['pactl','list','short',kind])
        return [r.split('\t')[:2] for r in p.stdout.splitlines() if len(r.split('\t'))>=2]
    for cmd in [['set-sink-mute','seven_lab','0'],['set-sink-volume','seven_lab','90%']]:
        host_cmd(['pactl',*cmd])
    before=rows('sink-inputs')
    sinks=rows('sinks');target=next((x[0] for x in sinks if x[1]=='seven_lab'),None)
    if target is not None:
        # Only the emulator is producing playback on this isolated CI runner.
        for idx,where in before:
            if idx.isdecimal() and where!=target:host_cmd(['pactl','move-sink-input',idx,'seven_lab'])
    for _ in range(4):adb('shell','input','keyevent','24')
    time.sleep(2)
    return dict(sink=target,before=before,after=rows('sink-inputs'))

def extracted(path):
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],timeout=16))
    streams=probe.get('streams',[]);v=[s for s in streams if s['codec_type']=='video'];a=[s for s in streams if s['codec_type']=='audio']
    stamps=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','frame=best_effort_timestamp_time','-show_frames','-of','json',str(path)],timeout=30)).get('frames',[])
    visuals=[];audio=[]
    if v:
        width,height=v[0]['width'],v[0]['height'];size=3*width*height
        proc=subprocess.Popen(['ffmpeg','-nostdin','-v','error','-threads','1','-i',str(path),'-map','0:v:0','-threads','1',
            '-vsync','0','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        try:
            for item in stamps:
                data=proc.stdout.read(size)
                if len(data)!=size:break
                frame=Image.frombytes('RGB',(width,height),data)
                marker=witness(frame)
                visuals.append([float(item['best_effort_timestamp_time']),marker])
        finally:
            proc.stdout.close();proc.wait(timeout=12)
    if a:
        pcm=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',str(path),'-map','0:a:0','-ac','1','-ar','16000','-f','s16le','pipe:1'],timeout=25)
        t0=float(a[0].get('start_time',0))
        for start in range(0,len(pcm)-639,640):
            tone=AudioProbe.classify(pcm[start:start+640])
            if tone:audio.append([round(t0+start/32000,5),tone])
    return dict(duration_s=float(probe['format'].get('duration',0)),video=v[0]['codec_name'] if v else None,audio=a[0]['codec_name'] if a else None,visuals=visuals,tones=audio)

def align(anchors,visuals,started):
    matched=[]
    for begin,end,program in anchors:
        if not program:continue
        rough=(begin+end)/2-started
        matches=[t for t,mark in visuals if mark and tuple(mark)==tuple(program) and abs(t-rough)<3]
        if matches and max(matches)-min(matches)<.6:
            matched.append((begin-max(matches),end-min(matches)))
    if len(matched)<2:return dict(matched=len(matched),verified=False,offset=started,span=None)
    lo=max(s[0] for s in matched);hi=min(s[1] for s in matched)
    if not 0<=hi-lo<=.45:return dict(matched=len(matched),verified=False,offset=started,span=None)
    return dict(matched=len(matched),verified=True,offset=(lo+hi)/2,span=[lo,hi])

def run(open_first,screenshot,fixture,emit,sound,out):
    adb("shell","settings","put","system","accelerometer_rotation","0")
    adb("shell","settings","put","system","user_rotation","0")
    open_first()
    emit('gesture-audio-route',**audio_route())
    captured=Path(out)/'emulator-private-gesture.webm'
    start=now()
    response=adb('emu','screenrecord','start','--size','432x768','--fps','16','--time-limit','140',str(captured.resolve()),timeout=14)
    ack=now()
    if 'KO' in response or 'OK' not in response:raise RuntimeError('emulator did not acknowledge composed recording')
    acts=[];anchors=[]
    def anchor():
        t=now()
        try:mark=witness(screenshot())
        except MissingCapture:mark=None
        anchors.append((t,now(),mark))
    try:
        time.sleep(2);anchor()
        sizes=re.findall(r"(\d+)x(\d+)",adb("shell","wm","size",timeout=7))
        dims=tuple(map(int,sizes[-1])) if sizes else screenshot().size
        for label,moves in [('spaced-up',[1]),('spaced-down',[-1]),('burst-up-last',[1,-1,1,-1,1])]:
            touch=[]
            for move in moves:
                old=now();w,h=dims;u,v=(.72,.26) if move==1 else (.26,.72)
                adb('shell','input','touchscreen','swipe',str(round(w*.42)),str(round(h*u)),str(round(w*.42)),str(round(h*v)),'135' if len(moves)>1 else '240')
                touch.append([move,old,now()])
                if len(touch)<len(moves):time.sleep(.10)
            time.sleep(3.8);anchor();end=now()
            target=0 if label=='spaced-down' else 1
            observed=controls();acts.append(dict(action=label,target=target,inputs=touch,end=end,visible=observed))
            emit('gesture-events',action=label,target=target,inputs=touch,controls=observed,network=network_observation(fixture.events,touch[0][1],touch[-1][1],end,target,touch[-1][2]),pulse_ms=sound.first('AB'[target],touch[-1][1]))
        adb('shell','input','keyevent','KEYCODE_BACK');time.sleep(.7)
        row=open_fixture_group('LABGROUP000','LAB00001B')
        t=now()
        clicked=accessibility(row,'click')
        if not clicked:hit_visible(row,dock=True)
        clear_playback_intros(1.2)
        time.sleep(10);anchor();end=now()
        acts.append(dict(action='explicit-B-from-category',target=1,inputs=[[0,t,t]],end=end,visible=controls()))
        emit('gesture-control-B',method='accessibility' if clicked else 'touch',network=network_observation(fixture.events,t,t,end,1,t))
    finally:
        stop=now()
        try:adb('emu','screenrecord','stop',timeout=15)
        except Exception:pass
        # Persist calibrated observations only. The raw display may have shown a device code.
        if captured.is_file():
            try:
                traces=extracted(captured);alignment=align(anchors,traces['visuals'],(start+ack)/2)
                areas=[]
                origin=alignment['offset']
                for action in acts:
                    begin=action['inputs'][-1][1];released=action['inputs'][-1][2];end=action['end'];want='AB'[action['target']]
                    marks=[(t,m)for t,m in traces['visuals'] if released<=origin+t<=end]
                    tones=[(t,m)for t,m in traces['tones'] if released<=origin+t<=end]
                    advanced=next((t2 for (t1,a),(t2,b) in zip(marks,marks[1:]) if a and b and a[0]==b[0]==want and a[1]!=b[1]),None)
                    sounded=next((t2 for (t1,a),(t2,b) in zip(tones,tones[1:]) if a==b==want and t2-t1<.025),None)
                    tail=[m for t,m in marks if origin+t>=end-1.4]
                    areas.append(dict(action=action['action'],expected=want,visible_count=len(marks),last_frames=[v for _,v in marks[-5:]],
                        observed_tones=sorted({v for _,v in tones}),stable_tail=bool(tail and all(v and v[0]==want for v in tail) and len({v[1] for v in tail if v})>=2),
                        advancing_ms=round((origin+advanced-begin)*1000) if advanced is not None and alignment['verified'] else None,
                        first_sound_ms=round((origin+sounded-begin)*1000) if sounded is not None and alignment['verified'] else None))
                emit('gesture-emulator-recording',source='virtual display and internal audio, emulator console WebM',start_bracket=[start,ack],stop_requested=stop,anchor_bounds=anchors,alignment=alignment,
                     duration_s=traces['duration_s'],video_codec=traces['video'],audio_codec=traces['audio'],areas=areas,
                     actual_tones={v:sum(code==v for _,code in traces['tones']) for v in 'AB'},frames=traces['visuals'])
            finally:captured.unlink(missing_ok=True)
