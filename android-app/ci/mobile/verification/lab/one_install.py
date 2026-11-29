"""Keep the installation witness and measure actual UI actions without erasing app data."""
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from labui import PACKAGE, adb, launch, locate, press, tree, label

OUT=Path(os.environ['GITHUB_WORKSPACE'])/'results'
TOKEN='/data/user/0/'+PACKAGE+'/files/seven-final-session'


def emit(stage, **values):
    with (OUT/'one-install.jsonl').open('a') as dest:
        dest.write(json.dumps(dict(stage=stage, host=time.monotonic(), **values))+'\n')


def stamp(stage):
    details=adb('shell','dumpsys','package',PACKAGE)
    stamp={key:re.findall(r'\b'+key+r'=([^\r\n]+)',details) for key in ('firstInstallTime','lastUpdateTime','versionCode')}
    token=adb('shell','cat',TOKEN)
    result=dict(token=token, stamps=stamp, device=adb('get-serialno'), package=PACKAGE)
    reference=OUT/'one-instance.json'
    if not reference.exists():reference.write_text(json.dumps(result))
    if result!=json.loads(reference.read_text()):raise RuntimeError('Android installation witness changed')
    emit(stage,**result)


def initialize():
    if PACKAGE!='com.manzilionellm.tvking.lab':raise RuntimeError('not LAB')
    if '1' not in (adb('shell','getprop','ro.kernel.qemu'),adb('shell','getprop','ro.boot.qemu')):raise RuntimeError('not AVD')
    token=uuid.uuid4().hex
    owner=adb('shell','stat','-c','%u','/data/user/0/'+PACKAGE)
    if not owner.isdigit() or int(owner)<10000:raise RuntimeError('unknown application UID')
    adb('shell',f'mkdir -p /data/user/0/{PACKAGE}/files && chown {owner}:{owner} /data/user/0/{PACKAGE}/files && echo {token} > {TOKEN} && chown {owner}:{owner} {TOKEN}')
    stamp('first-install')
    started=time.monotonic();launch()
    try:
        from ui_state import click
        target=locate(r'(?i)^(?:Search|Recherche|Rechercher)$',40)
        click(target)
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            if any(x.get('class')=='android.widget.EditText' and x.get('package')==PACKAGE for x in tree().iter('node')):
                emit('home-touch',passed=True,button='Search',response_ms=round(1000*(time.monotonic()-started)));break
        else:raise TimeoutError('Search field never appeared')
    except Exception as e:
        emit('home-touch',passed=False,error=type(e).__name__)
    adb('shell','am','force-stop',PACKAGE);launch()


def zap(env):
    from emulator_display import EmulatorDisplay
    disp=EmulatorDisplay(lambda task,**v:emit(task,**v))
    env['display']=disp
    for letter,direction in [('B',1),('A',-1)]:
        try:
            w,h=env['size']()
            t=time.monotonic()
            y0,y1=(.83,.17) if direction==1 else (.17,.83)
            adb('shell','input','swipe',str(round(.44*w)),str(round(h*y0)),str(round(.44*w)),str(round(h*y1)),'265')
            seen=env['optical'](letter,t,23)
            tone=env['sound'].first(letter,t)
            emit('one-zap',letter=letter,previous=('A' if direction==1 else 'B'),image=seen,
                 tone_ms=tone,passed=bool(seen.get('ok') and tone is not None))
        except Exception as e:emit('one-zap',letter=letter,passed=False,error=type(e).__name__)
    stamp('after-zaps')


if __name__=='__main__':
    initialize() if sys.argv[1]=='init' else stamp(sys.argv[1])
