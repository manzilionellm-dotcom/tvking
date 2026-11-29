"""Read the known source and two independent Android capture paths without changing the APK."""
import io,re,subprocess,tempfile,time
from pathlib import Path
from PIL import Image

def display_console(stop,records,witness):
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/'console.png'
        while not stop.is_set():
            path.unlink(missing_ok=True)
            start=time.monotonic()
            try:
                subprocess.run(['adb','emu','screenrecord','screenshot',str(path)],capture_output=True,timeout=8,check=True)
                im=Image.open(path).convert('RGB')
                w,h=im.size;center=im.crop((w//4,h//3,3*w//4,2*h//3));small=center.resize((24,24))
                fraction=sum(max(rgb)<16 for rgb in small.getdata())/(24*24)
                records.append(dict(clock=time.monotonic(),capture_s=round(time.monotonic()-start,3),marker=witness(im),dark_fraction=round(fraction,3)))
            except (OSError,ValueError,subprocess.SubprocessError):
                records.append(dict(clock=time.monotonic(),unavailable=True))
            stop.wait(2)

def android_layers(package):
    def read(*args):
        try:return subprocess.check_output(['adb','shell',*args],stderr=subprocess.DEVNULL,text=True,timeout=7)
        except (OSError,subprocess.SubprocessError):return ''
    power=read('dumpsys','power')
    layers=[l for l in read('dumpsys','SurfaceFlinger','--list').splitlines() if package in l and ('SurfaceView' in l or 'FlutterSurface' in l)]
    windows=read('dumpsys','window','windows')
    names_only=re.findall(r'(?:mCurrentFocus|mFocusedApp)[^\n]*',windows)
    codec=read('dumpsys','media.codec')
    audio=read('dumpsys','audio')
    return dict(foreground=any(package in line for line in names_only),awake='mWakefulness=Awake' in power,
                video_surfaces=len(layers),codec_names=sorted(set(re.findall(r'\b(?:c2|OMX)\.[a-zA-Z0-9_.-]*(?:avc|h264)[a-zA-Z0-9_.-]*',codec)))[:8],
                android_music_active=bool(re.search(r'state:started|state:\s*started',audio,re.I)))
