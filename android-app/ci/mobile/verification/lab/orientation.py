"""Map emulator-panel screenshots to the logical Android input display before injecting touches."""
import re,subprocess,time
from PIL import Image
from native_capture import AndroidCapture,MissingCapture
ROTATIONS=(None,Image.Transpose.ROTATE_90,Image.Transpose.ROTATE_270)
def transformed(img,op):return img if op is None else img.transpose(op)
def tested_mapping(raw,logical,witness):
    candidates=[op for op in ROTATIONS if transformed(raw,op).size==logical]
    if len(candidates)==1:return True,candidates[0]
    correct=[op for op in candidates if witness(transformed(raw,op)) is not None]
    return (True,correct[0]) if len(correct)==1 else (False,None)
def logical_view(adb):
    raw=adb('shell','dumpsys','window','displays',timeout=7)
    frame=re.search(r'DisplayFrames\s+w=(\d+)\s+h=(\d+)\s+r=(?:ROTATION_)?(\d+)',raw)
    if frame:return (int(frame[1]),int(frame[2])),int(frame[3])
    frame=re.search(r'DisplayInfo\{[^\n}]*?\breal\s+(\d+)\s*x\s*(\d+)[^\n}]*?\brotation\s+(\d+)',raw)
    if frame:return (int(frame[1]),int(frame[2])),int(frame[3])
    return None,None
class Viewport:
    def __init__(self):self.active=False
    def clear(self):self.active=False
    def setup(self,orientation,adb,console,witness,emit):
        self.active=False
        landscape=orientation=='landscape';rot='1' if landscape else '0'
        adb('shell','settings','put','system','accelerometer_rotation','0')
        adb('shell','settings','put','system','user_rotation',rot)
        try:adb('shell','wm','user-rotation','lock',rot,timeout=5)
        except (OSError,subprocess.SubprocessError):pass
        try:adb('emu','sensor','set','acceleration','9.78:0:0.81' if landscape else '0:9.78:0.81',timeout=4)
        except (OSError,subprocess.SubprocessError):pass
        self.guest=AndroidCapture(emit);start=time.monotonic();self.console=console
        self.logical=None;self.method=None;self.op=None
        status=None;native_size=None;raw_size=None;valid=False;last_guest=None
        while time.monotonic()-start<45:
            try:logical,status=logical_view(adb)
            except (OSError,subprocess.SubprocessError):logical,status=None,None
            if logical is not None and (logical[0]>logical[1])!=landscape:time.sleep(.5);continue
            try:
                last_guest=self.guest.sample();native_size=last_guest.size
                if logical is None:logical=native_size
                if (logical[0]>logical[1])!=landscape:time.sleep(.4);continue
                self.logical=logical
                raw=console.sample();raw_size=raw.size
                valid,op=tested_mapping(raw,logical,witness)
                if valid:
                    self.op=op;self.method='host-compositor';break
                if native_size==logical and time.monotonic()-start>18:
                    self.method='logical-guest';break
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):pass
        emit('android-logical-viewport',requested=orientation,logical=self.logical,reported_rotation=status,
            guest_size=native_size,host_compositor_size=raw_size,compositor_transform=self.op.name if self.op is not None else None,
            capture_method=self.method,independent_compositor_marker=witness(last_guest) if last_guest is not None else None,
            calibrated=bool(self.method),elapsed_ms=round(1000*(time.monotonic()-start)))
        if not self.method:raise RuntimeError('Android logical viewport or composed-display orientation unverified')
        self.active=True;return self.logical
    def status(self):
        if self.method=='logical-guest':
            return dict(method='ADB guest compositor, logical display verified',logical=self.logical)
        return dict(**self.console.status(),logical=self.logical,transform=self.op.name if self.op is not None else None)
    def sample(self):
        if self.method=='logical-guest':frame=self.guest.sample()
        else:
            frame=self.console.sample()
            if self.console.source=='ADB guest compositor' and frame.size==self.logical: return frame
            frame=transformed(frame,self.op)
        if frame.size!=self.logical:raise MissingCapture('Android logical viewport changed after calibration')
        return frame
