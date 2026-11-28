"""Measure only the two synthetic tones at a dedicated sink receiving Android's playback mix."""
import collections,math,os,shutil,struct,subprocess,threading,time
from audio_probe import AudioProbe

class AndroidSound:
    def __init__(self):
        self.events=collections.deque(maxlen=6000)
        self.sink='seven_android_playback'
        self.proc=None;self.reader=None;self.transport=None;self.thread=None
        self.setup_error=None;self.calibrated=False;self.routed=False;self.module=None
    def command(self,*args):
        return subprocess.run(args,text=True,capture_output=True,timeout=7)
    def __enter__(self):
        try:
            check=self.command('pactl','load-module','module-null-sink','sink_name='+self.sink,'rate=48000')
            if check.returncode or not check.stdout.strip().isdecimal():raise RuntimeError('dedicated monitoring sink unavailable')
            self.module=check.stdout.strip()
            self.reader=subprocess.Popen(['parec','--device='+self.sink+'.monitor','--raw','--format=s16le',
                    '--channels=1','--rate=16000','--latency-msec=20'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            self.thread=threading.Thread(target=self.read,daemon=True);self.thread.start()
            # Calibration is injected only before Android mirroring is launched and is discarded.
            self.command('pactl','set-sink-mute',self.sink,'0')
            self.command('pactl','set-sink-volume',self.sink,'85%')
            block=b''.join(struct.pack('<h',int(6000*math.sin(2*math.pi*440*i/16000))) for i in range(8000))
            before=time.monotonic()
            subprocess.run(['pacat','--device='+self.sink,'--raw','--format=s16le','--rate=16000','--channels=1'],
                           input=block,timeout=7,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
            stop=time.monotonic()+2
            while time.monotonic()<stop and self.first('A',before) is None:time.sleep(.04)
            self.calibrated=self.first('A',before) is not None
            self.events.clear()
            env=dict(os.environ,PULSE_SINK=self.sink,SDL_AUDIODRIVER='pulseaudio',SDL_VIDEODRIVER='dummy')
            self.command("adb","shell","cmd","media_session","volume","--stream","3","--set","10")
            binary=os.environ['SEVEN_SCRCPY']
            self.transport=subprocess.Popen([binary,'--no-video','--no-control','--no-window','--audio-source=playback',
                '--audio-dup','--audio-buffer=30','--audio-output-buffer=10','--require-audio'],env=env,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            stop=time.monotonic()+15
            while time.monotonic()<stop and self.transport.poll() is None:
                names=self.command('pactl','list','short','sinks').stdout.splitlines()
                ids=[n.split()[0] for n in names if len(n.split())>1 and n.split()[1]==self.sink]
                ins=self.command('pactl','list','short','sink-inputs').stdout.splitlines()
                self.routed=any(len(n.split())>1 and n.split()[1] in ids for n in ins)
                if self.routed:break
                time.sleep(.3)
            if not self.routed:self.setup_error='Android playback duplication did not open its dedicated sink'
        except (OSError,KeyError,subprocess.SubprocessError,RuntimeError) as e:
            self.setup_error=type(e).__name__
        return self
    def read(self):
        while True:
            block=self.reader.stdout.read(640)
            if len(block)!=640:return
            self.events.append((time.monotonic(),AudioProbe.classify(block)))
    def first(self,target,start):
        return AudioProbe.first(self,target,start)
    def since(self,start):
        return {program:sum(t>=start and p==program for t,p in self.events.copy())for program in 'AB'}
    def status(self):
        return dict(host_control_tone=self.calibrated,dedicated_sink_received_android=self.routed,
                    android_capture_process_alive=self.transport is not None and self.transport.poll() is None,
                    error=self.setup_error,method='Android 35 playback duplication; SDL/Pulse monitor; two 20 ms Goertzel windows',
                    host_buffer_ms=30,endpoint='Android playback mix, excluding the physical loudspeaker')
    def __exit__(self,*_):
        for p in (self.transport,self.reader):
            if p is not None and p.poll() is None:
                p.terminate()
                try:p.wait(timeout=4)
                except subprocess.TimeoutExpired:p.kill();p.wait(timeout=4)
        if self.thread:self.thread.join(timeout=2)
        if self.module is not None:
            try:self.command("pactl","unload-module",self.module)
            except (OSError,subprocess.SubprocessError):pass
