"""API 25 stable-live timing on real composed frames and an independent HLS decoder."""
import datetime
import json
import subprocess
import threading
import time
from pathlib import Path
from frame_motion import forward
from labui import adb, PACKAGE
from legacy_trials import inspect_audio
from media_fixture import witness
from native_surface_control import android_state
from soak_details import snapshot as moment

now=time.monotonic
utc=lambda:datetime.datetime.now(datetime.timezone.utc).isoformat()


def run(open_player,optical,capture,independent,fixture,sound,emit,out):
    stop=threading.Event();probes=[];worker=threading.Thread(target=independent,args=(stop,probes),daemon=True);worker.start()
    pending=[];states={};st_lock=threading.Lock();out=Path(out);fixture.legacy_mode='continuous'
    def forensic(index,media_stamp,last_info,interval):
        instant=moment(adb,PACKAGE,fixture,sound,start,last_info)
        part=out/f'freeze-{index:03d}';part.mkdir(exist_ok=True)
        emit('soak-forensics',incident=index,observed_at=media_stamp,interval_s=interval,**instant,independent=probes[-1] if probes else None)
        with st_lock:
            if len(states)>3:return
            states[index]=True
        # Keep one recording window and several known pixels when the display actually stops.
        if recording.acquire(blocking=False):
            try:
                clip=part/'emulator-AV.webm';epoch=now()
                answer=adb('emu','screenrecord','start','--size','240x360','--fps','8','--time-limit','15',str(clip),timeout=8)
                if 'KO' not in answer:
                    trace=android_state(PACKAGE);(part/'android-state.json').write_text(json.dumps(trace,indent=2));time.sleep(max(0,7-(now()-epoch)))
                    adb('emu','screenrecord','stop',timeout=10)
                    if clip.exists():emit('soak-event-audio',incident=index,epoch=epoch,capture=inspect_audio(clip,0,20))
            except Exception as exc:emit('soak-event-capture-failure',incident=index,error=type(exc).__name__)
            finally:recording.release()
    recording=threading.Lock()
    try:
        for attempt in range(3):
            try:
                open_player();ready=optical('A',now(),24)
                if not ready['ok']:raise RuntimeError('No composed moving A before the clock')
                limit=now()+14
                while not any(p.get('optical') and p['optical'][0]=='A' for p in probes) and now()<limit:time.sleep(.25)
                if not any(p.get('optical') and p['optical'][0]=='A' for p in probes):raise RuntimeError('Source failed independent calibration')
                break
            except Exception as exc:
                emit('soak-open-attempt',attempt=attempt+1,error=type(exc).__name__,method='same delivered and installed APK')
                if attempt==2:raise
        start=now();previous=None;prior=start;last_info={'marker':['A',ready['second_frame']],'elapsed_s':0};last_image=None
        emit('soak-start',utc=utc(),monotonic=start,required_seconds=5400,ready=ready,independent=probes[-1]);elapsed=0;longest=0;total=moves=missing=wrong=0;incident=0;outage=False;longest_no_capture=0;absent=None
        while elapsed<5400:
            sampled=now();image=None;mark=None;error=None
            try:image=capture();mark=witness(image)
            except Exception as exc:error=type(exc).__name__;missing+=1
            seen=now();elapsed=seen-start;total+=1
            gap=seen-prior;longest=max(longest,gap);moved=bool(previous and mark and mark[0]=='A' and forward(previous[0],mark,seen-previous[1]));wrong+=bool(mark and mark[0]!='A')
            if gap>6 and not outage:
                incident+=1;outage=True
                if incident<=4:
                    folder=out/f'freeze-{incident:03d}';folder.mkdir(exist_ok=True)
                    if last_image is not None:last_image.save(folder/'last-moving.png')
                    if image is not None:image.save(folder/'at-detection.png')
                t=threading.Thread(target=forensic,args=(incident,seen,last_info.copy(),round(gap,3)),daemon=True);t.start();pending.append(t)
            if mark and mark[0]=='A':previous=(mark,seen)
            if moved:
                moves+=1
                if outage:emit('freeze-end',incident=incident,utc=utc(),duration_s=round(gap,3));outage=False
                prior=seen;last_info={'marker':mark,'elapsed_s':round(elapsed,3)};last_image=image
            if image is None:
                if absent is None:absent=sampled
                longest_no_capture=max(longest_no_capture,seen-absent)
            else:absent=None
            emit('soak-sample',utc=utc(),elapsed_s=round(elapsed,3),optical=mark,advancing=moved,gap_s=round(gap,3),capture_method='emulator display / ADB fallback',sampling_s=round(seen-sampled,3),capture_error=error,independent=probes[-1] if probes else None)
            if elapsed<5400:time.sleep(min(1.1,max(0,5400-elapsed)))
        valid=[p for p in probes if start<=p['t']<=seen];(out/'independent-stable.json').write_text(json.dumps(valid))
        emit('soak-summary',utc=utc(),duration_s=round(elapsed,3),samples=total,advancing=moves,wrong=wrong,captures_missing=missing,observed_gaps_above_6s=incident,longest_observed_gap_s=round(longest,3),longest_no_capture_s=round(longest_no_capture,3),independent_probes=len(valid),independent_frames=sum(bool(x['optical'] and x['optical'][0]=='A') for x in valid),last=last_info)
        for seconds in (5,15,60):
            begin=now();idx=len(fixture.events);fixture.deny_until=begin+seconds;seq=[]
            while now()<fixture.deny_until:
                try:mark=witness(capture())
                except Exception:mark=None
                seq.append({'s':round(now()-begin,3),'mark':mark,'A_tone_ms':sound.first('A',now()-1.5)});time.sleep(min(1.1,max(0,fixture.deny_until-now())))
            restored=fixture.deny_until;after=optical('A',restored,60);denied=[e for e in fixture.events[idx:] if not e['independent'] and e['source']=='A' and e['status']==503]
            emit('server-cut',seconds=seconds,utc=utc(),down=begin,restored=restored,denied_phone_requests=len(denied),independent=probes[-1] if probes else None,during=seq,**after)
        result=adb('shell','am','send-trim-memory',PACKAGE,'RUNNING_CRITICAL');emit('memory-trim',accepted='Error' not in result,**optical('A',now(),25))
    finally:
        stop.set();worker.join(14)
        for thread in pending:thread.join(20)
