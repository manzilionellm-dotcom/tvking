"""Same two-channel route: sample the actual screen and compare touch with Android channel-down."""
import re,time,subprocess
from labui import adb,tree,PACKAGE
from catalog_view import caption
from media_fixture import witness
from native_capture import MissingCapture
from zap_identity import network_observation
def run(open_first,screenshot,optical,emit,fixture,sound):
    adb("shell","settings","put","system","accelerometer_rotation","0")
    adb("shell","settings","put","system","user_rotation","0")
    start=time.monotonic()
    open_first()
    emit("android-tone-opening",counts=sound.since(start),initial_A_ms_from_setup=sound.first("A",start),witness=sound.status())
    for method in ('swipe-standard','swipe-long','physical-channel-key','swipe-long','physical-channel-key'):
        # A current optical observation chooses the direction and the opposite programme.
        frame=screenshot();mark=witness(frame)
        if not mark:
            frame=screenshot();mark=witness(frame)
        if not mark:
            emit('input-comparison-missing',method=method,reason='initial display counter absent')
            continue
        previous=mark[0];idx=0 if previous=='A' else 1
        target=1-idx
        w,h=frame.size
        # Verify orientation using Android surface pixels and device input diagnostics.
        detail=adb('shell','dumpsys','input',timeout=9)
        rot=re.findall(r'(?:SurfaceOrientation|orientation)\s*[:=]\s*([0123])\b',detail)
        before=time.monotonic();start_event=len(fixture.events)
        coords=None
        if method=='physical-channel-key':
            adb('shell','input','keyevent','167' if idx==0 else '166')
        else:
            high,low=((.76,.28) if method=='swipe-standard' else (.86,.13))
            y1,y2=(high,low) if idx==0 else (low,high)
            coords=[round(w*.42),round(h*y1),round(w*.42),round(h*y2)]
            adb('shell','input','touchscreen','swipe',*map(str,coords),'240')
        released=time.monotonic()
        obs=optical('AB'[target],before,17)
        net=network_observation(fixture.events[start_event:],before,before,time.monotonic(),target,released)
        emit('input-comparison',method=method,prior=mark,target='AB'[target],screen=[w,h],android_orientation=rot[0] if rot else None,
             tone_counts_after_input=sound.since(before),input_coords=coords,input_duration_ms=round(1000*(released-before)),tone_ms=sound.first('AB'[target],before),observation=obs,network=net)
