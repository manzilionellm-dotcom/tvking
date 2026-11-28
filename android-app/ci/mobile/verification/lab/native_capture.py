"""Observe Android display composition, retaining command-level evidence when ADB is slow."""
import io
import struct
import subprocess
import time
from PIL import Image

class MissingCapture(RuntimeError):
    pass

class AndroidCapture:
    def __init__(self,log):
        self.log=log
        self.detail=[]
        self.rotation=None

    def sample(self):
        # Raw first: Android can spend seconds deflating a full-size PNG on these AVDs.
        for raw,timeout in ((True,13),(False,20),(True,23)):
            mode='adb-raw' if raw else 'adb-png'
            command=['adb','exec-out','screencap']+([] if raw else ['-p'])
            start=time.monotonic()
            try:
                data=subprocess.check_output(command,timeout=timeout,stderr=subprocess.DEVNULL)
                if raw:
                    frame=self.raw(data)
                else:
                    frame=Image.open(io.BytesIO(data));frame.load()
                    if frame.width<64 or frame.height<64:raise ValueError('invalid size')
                self.rotation=frame.size
                if self.detail:
                    self.log('display-capture-recovered',method=mode,elapsed_ms=round((time.monotonic()-start)*1000),previous=self.detail)
                    self.detail=[]
                return frame
            except (OSError,ValueError,subprocess.SubprocessError) as exc:
                self.detail.append({'method':mode,'error':type(exc).__name__,'timeout_s':timeout,
                                    'elapsed_ms':round((time.monotonic()-start)*1000)})
                self.detail=self.detail[-3:]
        self.log('display-capture-unavailable',attempts=self.detail)
        raise MissingCapture()

    @staticmethod
    def raw(data):
        if len(data)<16:raise ValueError('truncated display header')
        w,h,f=struct.unpack_from('<III',data)
        if not (64<=w<=8192 and 64<=h<=8192):raise ValueError('invalid display dimensions')
        channels={1:('RGBA',4),2:('RGBX',4),3:('RGB',3),5:('BGRA',4)}.get(f)
        if not channels:raise ValueError('unsupported display pixel format')
        mode,n=channels
        offset=len(data)-w*h*n
        if offset not in (12,16):raise ValueError('invalid display payload')
        return Image.frombytes('RGB',(w,h),data[offset:],'raw',mode) if mode in ('RGB','RGBX') else Image.frombytes('RGBA',(w,h),data[offset:],'raw',mode).convert('RGB')

    def recorder(self,witness):
        """Independent composed-display readback for SurfaceView, after a missed initial open."""
        start=time.monotonic()
        try:
            data=subprocess.check_output(['adb','exec-out','screenrecord','--time-limit','3','--bit-rate','2500000',
                '--output-format=h264','-'],timeout=14,stderr=subprocess.DEVNULL)
            # Sample six frames and retain only decoded A/B counter values.
            frames=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-threads','1','-f','h264','-i','pipe:0','-threads','1',
                '-vf','fps=5,scale=432:768:force_original_aspect_ratio=decrease,pad=432:768:(ow-iw)/2:(oh-ih)/2',
                '-frames:v','6','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],input=data,timeout=14,stderr=subprocess.DEVNULL)
            frame_bytes=432*768*3
            marks=[witness(Image.frombytes('RGB',(432,768),frames[i:i+frame_bytes])) for i in range(0,len(frames)-frame_bytes+1,frame_bytes)]
            return dict(markers=marks,elapsed_ms=round((time.monotonic()-start)*1000),error=None)
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            return dict(markers=[],elapsed_ms=round((time.monotonic()-start)*1000),error=type(exc).__name__)
