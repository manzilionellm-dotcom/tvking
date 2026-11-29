"""Independent PCM observations from all existing PulseAudio monitor sources on a disposable runner."""
import array,collections,subprocess,threading,time,re
from audio_probe import AudioProbe
class AudioRoutes:
    def __init__(self):
        self.readers={};self.records={};self.workers=[]
    def __enter__(self):
        sources=subprocess.check_output(['pactl','list','short','sources'],text=True).splitlines()
        for idx,line in enumerate(sources):
            fields=line.split()
            if len(fields)<2 or not fields[1].endswith('.monitor'):continue
            tag='seven_lab' if fields[1]=='seven_lab.monitor' else 'other_'+str(idx)
            r=subprocess.Popen(['parec','--device='+fields[1],'--raw','--format=s16le','--channels=1','--rate=16000','--latency-msec=20'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            self.readers[tag]=r;self.records[tag]=collections.deque(maxlen=6500)
            def read(key,proc):
                while True:
                    data=proc.stdout.read(640)
                    if len(data)!=640:break
                    v=array.array('h',data)
                    self.records[key].append((time.monotonic(),AudioProbe.classify(data),max(v)-min(v)))
            w=threading.Thread(target=read,args=(tag,r),daemon=True);w.start();self.workers.append(w)
        return self
    def __exit__(self,*args):
        for r in self.readers.values():
            r.terminate();r.wait(timeout=4)
    def first(self,name,start):
        obs=[]
        for data in self.records.values():
            prev=None
            for tm,code,_ in data.copy():
                if tm<start:continue
                if prev==code==name:obs.append(round(1000*(tm-start)));break
                prev=code
        return min(obs) if obs else None
    def report(self,start):
        return {ch:{'blocks':len(frames),'range_max':max((k[2]for k in frames),default=0),'counts':dict(collections.Counter(k[1]or'unknown'for k in frames))}
                for ch,v in self.records.items()if (frames:=[k for k in v.copy() if k[0]>=start])}
    def canary(self):
        start=time.monotonic()
        subprocess.run(['adb','shell','am','start','-n','seven.motion.labtone/.ToneActivity'],check=True,capture_output=True,timeout=12)
        deadline=start+13
        while time.monotonic()<deadline and self.first('B',start) is None:time.sleep(.2)
        # Finish the positive control and verify its package is stopped before measuring 7 MOTION.
        subprocess.run(['adb','shell','am','force-stop','seven.motion.labtone'],check=True,timeout=10)
        time.sleep(1)
        return dict(control='independent Android AudioTrack 440 then 880 Hz, package stopped before any app play',
                    A_ms=self.first('A',start),B_ms=self.first('B',start),sinks=self.report(start))
def app_tracks():
    txt=subprocess.run(['adb','shell','dumpsys','audio'],capture_output=True,text=True,timeout=15).stdout
    uid_text=subprocess.check_output(['adb','shell','cmd','package','list','packages','-U','com.manzilionellm.tvking.lab'],text=True)
    uid=re.search(r'\buid:(\d+)\b',uid_text)
    relevant=[]
    if uid:
        for ln in txt.splitlines():
            if not re.search(r'\b'+uid[1]+r'\b',ln):continue
            relevant.extend(re.findall(r'(?:state\s*:\s*|state=)(started|paused|stopped|released)|\b(USAGE_MEDIA|CONTENT_TYPE_MOVIE)\b',ln,re.I))
    return {'uid_seen':bool(uid and uid[1] in txt),'audio_flags':sorted({a for match in relevant for a in match if a})}
