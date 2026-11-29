"""Date a change of output tone from the Android emulator console's separate A/V recorder."""
import json
import math
from pathlib import Path
import subprocess
import time
from audio_probe import AudioProbe

def console(*args):
    result=subprocess.run(['adb','emu','screenrecord',*args],capture_output=True,text=True,timeout=14,check=True)
    if 'KO' in result.stdout or 'KO' in result.stderr:raise RuntimeError('Android console recorder refused request')

def audio_frames(path):
    probe=subprocess.check_output(['ffprobe','-v','error','-select_streams','a:0','-show_entries',
        'frame=pts_time,nb_samples,sample_rate:stream=sample_rate','-of','json',str(path)],timeout=15)
    meta=json.loads(probe)
    if not meta.get('frames') or not meta.get('streams'):raise ValueError('No decoded Android output')
    rate=int(meta['streams'][0]['sample_rate'])
    fs=[(float(x['pts_time']),int(x['nb_samples'])/rate) for x in meta['frames'] if 'pts_time' in x]
    if not fs:raise ValueError('No Android audio timestamps')
    gaps=[abs(t-(q+d)) for (q,d),(t,_) in zip(fs,fs[1:])]
    if max(gaps,default=0)>.055:raise ValueError('Non-contiguous audio clock')
    pcm=subprocess.check_output(['ffmpeg','-v','error','-nostdin','-i',str(path),'-map','0:a:0',
        '-ac','1','-ar','16000','-f','s16le','pipe:1'],timeout=20,stderr=subprocess.DEVNULL)
    if abs(len(pcm)/32000-(fs[-1][0]+fs[-1][1]-fs[0][0]))>.08:raise ValueError('Decoded PCM duration differs from WebM timestamps')
    events=[(fs[0][0]+(i+640)/32000,AudioProbe.classify(pcm[i:i+640])) for i in range(0,len(pcm)-639,640)]
    return events,fs[-1][0]+fs[-1][1],fs[0][0],max(gaps,default=0)

def measure(events,start,stop,first_gesture,last_gesture,target):
    lo,hi=start
    out={'first_sound_ms':None,'first_sound_earliest_ms':None,'first_sound_latest_ms':None}
    opposite='B' if target=='A' else 'A'
    preceding=[x for t,x in events if hi+t<=first_gesture and lo+t>=first_gesture-0.65]
    out['pre_confirmed_opposite']=sum(x==opposite for x in preceding)>=2
    if not out['pre_confirmed_opposite']:
        out['cause']='previous programme tone unconfirmed';return out
    # Demanding a change after the last command also excludes a target already audible
    # during a burst. A brief silence between the first and final commands is permitted.
    prior=[x for t,x in events if hi+t<=last_gesture and lo+t>=last_gesture-.22]
    if prior.count(target)>=2:
        out['cause']='target already audible before final input';return out
    for (t,old),(end,current) in zip(events,events[1:]):
        if current!=target or old!=target or lo+t-.020<last_gesture:continue
        lower=(lo+end-last_gesture)*1000
        upper=(hi+end-last_gesture)*1000
        if lower<0 or hi+end>stop[1]+.08:continue
        out.update(first_sound_ms=math.ceil(upper),first_sound_earliest_ms=math.floor(lower),
                   first_sound_latest_ms=math.ceil(upper),cause=None)
        break
    if out['first_sound_ms'] is None:out['cause']='no qualified transition before recording stopped'
    return out

class ConsoleAudio:
    def __init__(self,out):
        self.clip=Path(out)/'current-audio.webm';self.active=False
    def start(self):
        self.abort()
        a=time.monotonic();console('start','--size','240x360','--fps','8','--time-limit','75',str(self.clip))
        self.start_bounds=(a,time.monotonic());self.active=True
        time.sleep(.80)
    def abort(self):
        if self.active:
            try:console('stop')
            except (RuntimeError,subprocess.SubprocessError):pass
            self.active=False
        self.clip.unlink(missing_ok=True)
    def finish(self,first_gesture,last_gesture,target):
        item={'first_sound_ms':None}
        try:
            time.sleep(1.15)
            a=time.monotonic();console('stop');stop=(a,time.monotonic());self.active=False
            events,end_pts,begin_pts,gap=audio_frames(self.clip)
            lo,hi=self.start_bounds
            # Recorders can trail their stop call slightly. Reject clocks that disagree by >180 ms.
            duration_lower=stop[0]-hi
            duration_upper=stop[1]-lo
            mismatch=max(0,duration_lower-end_pts,end_pts-duration_upper)
            item.update(record_start_command_width_ms=round(1000*(hi-lo)),audio_start_pts_s=begin_pts,
                        audio_end_pts_s=end_pts,pcm_window_count=len(events),audio_clock_gap_ms=round(gap*1000),
                        clock_endpoint_mismatch_ms=round(mismatch*1000),
                        audio_observed_until_lower_ms=round((lo+end_pts-last_gesture)*1000))
            if mismatch>.18 or hi-lo>.25:raise ValueError('WebM/host clock disagreement')
            item.update(measure(events,self.start_bounds,stop,first_gesture,last_gesture,target))
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyError) as e:
            item.update(cause=str(e)[:95] if isinstance(e,(ValueError,RuntimeError)) else type(e).__name__)
        finally:self.abort()
        return item
