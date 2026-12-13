"""Parcours sur APK déjà signé. Les vidéos contiennent uniquement les mires locales."""
import io
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path
from PIL import Image, ImageChops, ImageStat
from smoke import Smoke, ADD, FULLSCREEN, PLAYLIST_URL
from hd_video import marker

serial, folder, profile = sys.argv[1:]
out = Path(folder)
proof = out/'proof'
s = Smoke(serial, out, profile)
mode = os.environ['EMOTION_FOCUS_TEST']
tv = profile == 'tv'
clock = time.monotonic
start = clock()
data = dict(profile=profile, mode=mode, code=int(os.environ['EMOTION_EXPECTED_VERSION_CODE']),
            phase='init', trials=[], logs=[], audio=None)
paths = ('direct.ts', 'sports.ts')


def ms():
    return round(1000*(clock()-start))


def save(phase=None):
    if phase:
        data['phase'] = phase
    (proof/'result.json').write_text(json.dumps(data, indent=2))


def counts():
    return [s.media_count(x) for x in paths]


def logs():
    # N'exporter que le type d'événement, les numéros locaux et l'heure appareil.
    raw = s.adb('logcat', '-d', '-v', 'epoch', 'ExoPlayerImpl:I', 'flutter:I',
                'EV2cmd:I', '*:S', check=False)
    rows = []
    for line in raw.splitlines():
        t = re.match(r'^\s*(\d+\.\d+)', line)
        a = re.search(r'\bEV2 (\d+ \d+ \d+ [a-z_]+)\s*$', line)
        b = re.search(r'ExoPlayerImpl\s*:\s*(Init|Release)\s', line)
        c = re.search(r'EV2cmd\s*:\s*([0-9]+_[a-z0-9_-]+)\s*$', line)
        if t and (a or b or c):
            rows.append([float(t[1]), (a or b or c)[1]])
    data['logs'] = rows
    save()


def screen():
    return s.adb('exec-out', 'screencap', '-p', binary=True)


def frame(raw, bounds):
    im = Image.open(io.BytesIO(raw)).convert('RGB')
    if bounds:
        im = im.crop(bounds)
    else:
        w, h = im.size
        width = min(w, round(h*16/9))
        im = im.crop(((w-width)//2, 0, (w+width)//2, h))
    return im.resize((320, 180))


def measure(raw, bounds=None):
    im = frame(raw, bounds)
    expected = [(1,0,0),(0,1,0),(1,1,0),(0,0,1),(1,0,1),(0,1,1)]
    active, inactive = [], []
    for i, mask in enumerate(expected):
        region = im.crop((int(320*(i+.22)/6), 49, int(320*(i+.78)/6), 131))
        for bit, val in zip(mask, ImageStat.Stat(region).median):
            (active if bit else inactive).append(val)
    level = sorted(active)[4]
    # Les deux angles évitent le nom de chaîne, le logo et les boutons.
    tags = []
    for box in [(130,75,138,78), (182,105,190,108)]:
        r,g,b = ImageStat.Stat(im.crop(box)).median
        tags.append(0 if min(g,b)>max(12,1.65*r) else
                    1 if min(r,b)>max(12,1.65*g) else None)
    aligned = level > 8 and min(active)>level*.5 and max(inactive)<level*.5
    mark = tags[0] if tags[0] == tags[1] and aligned else None
    whites = sum(min(rgb)>115 for rgb in im.crop((146,106,174,112)).getdata())
    shade = aligned and level <= 140 and whites >= 2
    clear = aligned and level > 140
    return im, dict(marker=mark, level=level, veil=shade, clear=clear)


def motion(a, b, low=False):
    if a is None:
        return None
    diff = ImageChops.difference(a,b)
    # Les incrustations, le logo et les commandes centrales sont exclus.
    changes = 0
    for box in ((18,40,92,140),(228,40,302,140)):
        changes += sum(max(rgb)>(6 if low else 28) for rgb in diff.crop(box).getdata())
    return round(changes/28400, 5)


def prepare():
    global line, other, area, rowbox, sportsbox, tapfull, pid
    s.resolve_activity()
    (out/'slow-source-release').write_text('release')
    save('source')
    s.launch()
    s.ready()
    s.select(ADD)
    fields = s.source_fields(s.wait_labels(('M3U URL', 'URL M3U')))
    s.activate_source_field(fields[0], 'import-url')
    s.adb('shell', 'input', 'text', PLAYLIST_URL)
    s.key('KEYCODE_BACK')
    s.select(('Load my channels', 'Charger mes chaînes'))
    s.wait_labels(('Playlist ready', 'Liste prête'), timeout=60)
    s.select(('Close', 'Fermer'))
    save('channels')
    s.launch()
    line = s.channels_list()
    s.select((line,), activate=False)
    name = ('Aperçu vidéo de Emotion QA Direct',)
    tree = s.wait_labels(name)
    area = s.bounds(s.matching(tree,name)[0])
    rowbox = s.bounds(s.matching(tree,(line,))[0])
    other = s.other_channel_label(tree,line)
    sportsbox = s.bounds(s.matching(tree,(other,))[0])
    current = s.wait_labels(('En direct',),timeout=40)
    tapfull = None if tv else s.center(s.bounds(s.matching(current,FULLSCREEN)[0]))
    pid = s.require_alive()
    data.update(bounds=area, selectedBounds=rowbox, sportsBounds=sportsbox)
    s.adb('logcat','-c')
    save('prepared')


def act(row, kind):
    cmd = {'back':'keyevent KEYCODE_BACK','wake':'keyevent KEYCODE_WAKEUP',
           'sleep':'keyevent KEYCODE_SLEEP'}
    if tv:
        cmd.update(sports='keyevent KEYCODE_DPAD_DOWN', direct='keyevent KEYCODE_DPAD_UP',
                   ok='keyevent KEYCODE_DPAD_CENTER')
    else:
        for k,pos in [('sports',s.center(sportsbox)),('direct',s.center(rowbox)),('ok',tapfull)]:
            cmd[k]='tap %s %s' % pos
    t = ms()
    name = str(row['i'])+'_'+kind
    s.adb('shell','log -t EV2cmd '+name+'; input '+cmd[kind])
    row.setdefault('actions',[]).append([kind,t,ms(),counts()])
    return t


def observed(row, label, t, target, full=False, limit=12, insist=True):
    history = row.setdefault(label, [])
    prev = None
    result = False
    while ms()-t < limit*1000:
        raw = screen()
        now = ms()
        img, obs = measure(raw, None if full else area)
        d = motion(prev, img, obs['veil'])
        obs.update(afterMs=now-t, changed=d, requests=counts())
        history.append(obs)
        if obs['marker']==target and obs['clear']:
            if prev is not None and d>.005 and now-t<=limit*1000:
                result=True
            prev=img
        else:
            prev=None
        if result or (not insist and len(history)>=2):
            break
        time.sleep(.18)
    if history:
        (proof/('%02d-'%row['i']+label+'.png')).write_bytes(raw)
    save()
    return result


def same_row(row):
    root, _ = s.tree()
    match = s.matching(root,(line,))
    if not match:
        return False
    node = match[0]
    row.update(selected=node.get('selected')=='true', focus=node.get('focused')=='true',
               sameBounds=s.bounds(node)==rowbox, landscape=s.landscape(root),
               alive=s.require_alive()==pid)
    return row['selected'] and (not tv or row['focus']) and row['sameBounds'] and row['landscape'] and row['alive']


def trial(i, case='normal', record=True):
    row=dict(i=i,case=case,beginMs=ms(),beginRequests=counts(),passed=False)
    data['trials'].append(row)
    save('trial-%02d'%i)
    rec = s.start_recording('round-%02d'%i,limit=120) if record else None
    try:
        # Deux mires testsrc2, compteurs intégrés, cyan 720 et magenta 1080.
        t=act(row,'sports')
        sport=observed(row,'hd',t,1)
        t=act(row,'direct')
        if case=='rapid':
            act(row,'sports')
            t=act(row,'direct')
        direct=None if case in ('early','rapid') else observed(row,'sd',t,0)
        if case=='normal':
            time.sleep(1)
        if case=='network':
            s.adb('reverse','--remove','tcp:18472')
        row['beforeOpen']=counts()
        t=act(row,'ok')
        if case=='double':
            act(row,'ok')
        if case=='sleep':
            act(row,'sleep')
            time.sleep(3)
            act(row,'wake')
            s.key('KEYCODE_MENU')
        if case=='network':
            time.sleep(4)
            s.adb('reverse','tcp:18472','tcp:18472')
            row['restoreMs']=ms()
        if case!='cancel':
            clear=observed(row,'fullscreen',t,0,full=True)
            # Fenêtre fixe de preuve. Le compteur redevient lisible une fois
            # les contrôles du lecteur masqués, même si le voile persiste.
            time.sleep(max(0,(t+13500-ms())/1000))
            raw=screen()
            img,end=measure(raw)
            row['lastFull']=end
            row['lastFullMs']=ms()-t
            (proof/('%02d-final.png'%i)).write_bytes(raw)
            row['fullOk']=clear and end['clear'] and end['marker']==0
            row['sourceRequested']=counts()[0]>row['beforeOpen'][0]
        t=act(row,'back')
        returned=observed(row,'returned',t,0)
        row['backOk']=returned and same_row(row)
        row['passed']=bool(sport and direct is not False and row['backOk'] and
                           (case=='cancel' or (row['fullOk'] and row['sourceRequested'])))
        row['endRequests']=counts()
    finally:
        if case=='network':
            s.adb('reverse','tcp:18472','tcp:18472',check=False)
        save()
        if record:
            movie = s.stop_recording(rec)
            (out/movie).replace(proof/movie)
        logs()


def main():
    prepare()
    if mode=="controls":
        from controls import run
        return run(sys.modules[__name__])
    if mode=="format_probe":
        from format_probe import run
        return run(sys.modules[__name__])
    if mode=='cinema_proof':
        from cinema_proof import run
        return run(sys.modules[__name__])
    if mode=='long':
        from fullscreen_long import run
        return run(sys.modules[__name__])
    if mode=='stress':
        from fullscreen_stress import run
        return run(sys.modules[__name__])
    if mode=='vod':
        from fullscreen_vod import run
        return run(sys.modules[__name__])
    if mode=='unrecorded':
        from fullscreen_unrecorded import run
        return run(sys.modules[__name__])
    if mode=='formats':
        from fullscreen_formats import run
        return run(sys.modules[__name__])
    if mode=='additional':
        from fullscreen_mobile_tv import run
        return run(sys.modules[__name__])
    if mode=='tvdiagnostic':
        from fullscreen_diagnostic import run
        return run(sys.modules[__name__])
    if mode=='wakecheck':
        # Comparaison sur AVD frais. Même geste, même délai et même contrôle
        # d'image. La sonde d'état ci-dessous intervient après le verdict.
        for i in range(1,4):
            trial(i,'sleep')
            row=data['trials'][-1]
            state=s.adb('shell','dumpsys','window','windows',check=False)
            row['foreground']=any(s.package in l and 'mCurrentFocus=' in l for l in state.splitlines())
            power=s.adb('shell','dumpsys','power',check=False)
            row['awake']='mWakefulness=Awake' in power
            if 'selected' not in row:
                row['extraRowRead']=same_row(row)
            raw=screen()
            _, image=measure(raw,area)
            row['extraImage']=image
            row['extraAtMs']=ms()
            (proof/('%02d-after-probe.png'%i)).write_bytes(raw)
            save()
            if not (row.get('backOk') or row.get('extraRowRead')):
                break
        save('done')
        return len(data['trials'])==3 and all(r['passed'] for r in data['trials'])
    if mode=='remaining':
        first=int(os.environ['EMOTION_FIRST_TRIAL'])
        assert 1 <= first <= 10
        for i in range(first,11):
            trial(i)
            row=data['trials'][-1]
            # Une capture ADB tardive reste un échec du contrôle chronométré.
            # Vérifier quand même la ligne après le film avant de poursuivre.
            if 'selected' not in row:
                row['extraRowRead']=same_row(row)
                save()
            if not (row.get('backOk') or row.get('extraRowRead')):
                break
        save('done')
        return len(data['trials'])==11-first and all(r['passed'] for r in data['trials'])
    n=1 if mode=='baseline' else 10
    for i in range(1,n+1):
        trial(i)
        if not data['trials'][-1].get('backOk'):
            break
    save('done')
    return len(data['trials'])==n and all(r['passed'] for r in data['trials'])


if __name__=='__main__':
    try:
        sys.exit(0 if main() else 1)
    except Exception as exc:
        data['problem']=type(exc).__name__
        data['lines']=[x.lineno for x in traceback.extract_tb(exc.__traceback__)]
        save()
        raise
