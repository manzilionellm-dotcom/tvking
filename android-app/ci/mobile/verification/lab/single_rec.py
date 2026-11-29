"""Observe app-private recording and Android publication during a genuine REC session."""
import hashlib
import os
import re
import subprocess
import time
from pathlib import Path

def run(env):
    adb,tap,now,emit=(env[x] for x in ('adb','tap','now','emit'))
    from public_store import visible as public
    control=env['rec_control']
    pkg=env['PACKAGE'];db='/data/user/0/'+pkg+'/app_flutter/tv_king.db'
    stop=r"(?im)^\s*(?:STOP|Arrêter|REC\s*·\s*(?:tap to stop|appuie pour arrêter))\s*$"
    def cmd(*args):
        p=subprocess.run(['adb','shell',*args],capture_output=True,text=True,timeout=12)
        return p.stdout.strip() if p.returncode==0 else ''
    def rows():
        return [line.split(',') for line in cmd('/data/local/tmp/seven-rec-rows',db).splitlines() if re.match(r'^\d+,',line)]
    def state(stage,started):
        listing=cmd("find /sdcard/Android/data/"+pkg+"/files/Recordings /data/user/0/"+pkg+"/app_flutter/Recordings '/sdcard/Movies/7 MOTION' -type f -exec stat -c '%n %s' {} \\; 2>/dev/null; true")
        sizes=[]
        for line in listing.splitlines():
            try:name,n=line.rsplit(' ',1);n=int(n)
            except ValueError:continue
            sizes.append(dict(scope='public-files' if '/Movies/' in name else 'private',file=hashlib.sha256(Path(name).name.encode()).hexdigest()[:10],extension=Path(name).suffix.lstrip('.')[:8],bytes=n))
        service=cmd('dumpsys','activity','services',pkg)
        records=rows()
        emit('rec-forensic',phase=stage,elapsed_s=round(now()-started,2),pid=cmd('pidof',pkg),
             rec_service='RecordingForegroundService' in service or 'RecForegroundService' in service or 'RecordingCaptureService' in service,
             foreground='isForeground=true' in service,rows=records,files=sizes,published=sorted(public()),
             fixture_A_last15=sum(e['source']=='A' and not e['independent'] and e['t']>now()-15 for e in env['fixture'].events))
    def log_signatures():
        data=adb('logcat','-d','-v','brief','*:W',timeout=30)
        terms=['ENOSPC','No space left','FATAL EXCEPTION','OutOfMemory','Permission Denial','FFmpegKit','MediaMuxer','remux','MediaProvider','GalleryExporter','RecForeground']
        return {word:sum(word.lower() in l.lower() for l in data.splitlines()) for word in terms}
    from ui_state import click,focus_channel,curated_state
    from labui import launch as android_launch, clear_playback_intros
    def launch():
        for attempt in range(4):
            try:
                return android_launch()
            except (OSError, ValueError, IndexError, subprocess.SubprocessError) as e:
                emit('fixture-launch-retry', attempt=attempt+1, error=type(e).__name__)
                if attempt==3:raise
                subprocess.run(['adb','wait-for-device'],timeout=30,check=True)
                time.sleep(1+attempt)

    from labui import permit_cellular
    from one_install import zap, emit as session_event
    from emulator_display import EmulatorDisplay
    from seeded_video import create_and_open
    env['display']=EmulatorDisplay(lambda task,**values:session_event(task,**values))
    launch()
    # Match the normal entry used by the two-programme regression benchmark.
    # The fixture may seed an empty QA catalogue once, never clear or replace user data.
    try:
        selected=create_and_open(2,env['swipe'],emit)
    except Exception as exc:
        emit('fixture-navigation-incomplete',error=type(exc).__name__)
        selected=None
    if selected is None:
        from ui_state import candidate
        from labui import set_field, fields, ime_shown
        try:
            click(candidate(r'(?im)^\s*(Search|Recherche|Rechercher)\s*$',12))
            entry=fields(minimum=1,timeout=12)[0]
            set_field(entry,'LAB00000A')
            if ime_shown():adb('shell','input','keyevent','KEYCODE_BACK')
            for row in env['tree']().iter('node'):
                if row.get('class')!='android.widget.EditText' and re.search(r'LAB00000A',env['caption'](row),re.I):
                    selected=row;break
        except Exception as exc:emit('fixture-search-incomplete',error=type(exc).__name__)
    verified=False
    if selected is not None:
        env['import_list']=lambda count:selected
        try:
            env['open_first']()
            verified=True
        except Exception as exc:emit('first-zap-precondition',verified=False,error=type(exc).__name__)
    import probe35
    return probe35.run(env, verified)
