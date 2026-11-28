"""Reopen the saved public videos after reboot of the dedicated recording emulator."""
import re
import subprocess
import time

def after_reboot(saved,adb,public_mp4,media_file,optical,sound,emit):
    adb('reboot',timeout=8)
    deadline=time.monotonic()+200
    while time.monotonic()<deadline:
        try:
            if adb('shell','getprop','sys.boot_completed',timeout=5)=='1':break
        except (OSError,subprocess.SubprocessError):pass
        time.sleep(2)
    else:raise TimeoutError('Android failed to complete the recording-reopen reboot')
    adb('shell','input','keyevent','224');adb('shell','wm','dismiss-keyguard')
    deadline=time.monotonic()+35;present=set()
    while time.monotonic()<deadline:
        try:present=public_mp4()
        except (ValueError,OSError,subprocess.SubprocessError):pass
        if set(saved)<=present:break
        time.sleep(1)
    for row,(digest,requested) in saved.items():
        if row not in present:
            emit('REC-after-device-reboot',row=row,requested_s=requested,present=False);continue
        evidence=media_file(row,requested)
        uri=f'content://media/external/video/media/{row}'
        result=adb('shell','cmd','package','resolve-activity','--brief','-a','android.intent.action.VIEW','-d',uri,'-t','video/mp4')
        component=next((s.strip() for s in result.splitlines() if re.fullmatch(r'[\w.]+/[\w.$]+',s.strip())),None)
        viewer=None;tone=None
        if component and not component.endswith('ResolverActivity'):
            start=time.monotonic()
            adb('shell','am','start','--grant-read-uri-permission','-n',component,'-a','android.intent.action.VIEW','-d',uri,'-t','video/mp4')
            viewer=optical('A',start,16);tone=sound.first('A',start)
            adb('shell','input','keyevent','KEYCODE_BACK')
        emit('REC-after-device-reboot',row=row,requested_s=requested,present=True,
             expected_sha256=digest,same_file=evidence['sha256']==digest,file=evidence,
             resolved_viewer=component,viewer_observation=viewer,tone_at_output_ms=tone)
