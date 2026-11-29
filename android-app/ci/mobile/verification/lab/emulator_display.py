"""Read the Android Emulator's composed display on the host, with guest ADB fallback."""
import glob,os,struct,subprocess,tempfile,time
from pathlib import Path
from PIL import Image
from native_capture import AndroidCapture

class EmulatorDisplay(AndroidCapture):
    def __init__(self,log):
        super().__init__(log)
        self.console_fail=0;self.source=None;self.latencies=[];self.completed=0;self.mixed_probe=0
    def status(self):
        return dict(method=self.source,observed_count=self.completed,last_capture_ms=self.latencies[-1] if self.latencies else None)
    def sample(self):
        if self.console_fail<3:
            start=time.monotonic()
            try:
                with tempfile.TemporaryDirectory(prefix='seven-display-',dir=os.environ.get('RUNNER_TEMP')) as folder:
                    result=subprocess.run(['adb','emu','screenrecord','screenshot',folder],capture_output=True,timeout=5)
                    if result.returncode or b'KO' in result.stdout:raise RuntimeError('console screenshot rejected')
                    stop=time.monotonic()+1.5
                    while True:
                        paths=list(Path(folder).glob('*.png'))
                        if len(paths)==1:
                            with Image.open(paths[0]) as raw:
                                frame=raw.convert('RGB');frame.load()
                            if min(frame.size)>=128:break
                        if time.monotonic()>stop:raise RuntimeError('console screenshot unavailable')
                        time.sleep(.02)
                prior=self.source;self.source='Android Emulator composed display console';self.rotation=frame.size
                self.console_fail=0;self.completed+=1
                self.latencies=(self.latencies+[round((time.monotonic()-start)*1000)])[-25:]
                if prior!=self.source:
                    self.log('optical-capture-method',method=self.source,dimensions=frame.size,elapsed_ms=self.latencies[-1])
                return frame
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
                self.console_fail+=1
        prior=self.source;self.source='ADB guest compositor';start=time.monotonic()
        frame=super().sample();self.completed+=1
        self.latencies=(self.latencies+[round((time.monotonic()-start)*1000)])[-25:]
        if prior!=self.source:self.log('optical-capture-method',method=self.source,dimensions=frame.size,elapsed_ms=self.latencies[-1])
        return frame
    def cross_check(self,witness):
        try:
            before=time.monotonic();marker=witness(super().sample())
            self.log('optical-independent-compositor',guest_marker=marker,elapsed_ms=round(1000*(time.monotonic()-before)))
        except (RuntimeError,ValueError,OSError,subprocess.SubprocessError):pass
