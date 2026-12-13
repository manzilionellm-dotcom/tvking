"""Chronométrer les requêtes locales et les événements de la variante QA.

Réservé au laboratoire jetable. Les horloges Android et hôte ne sont
jamais soustraites l'une de l'autre. Aucun logcat brut ne sort du banc.
"""
import json
from pathlib import Path
import re
import sys
import time
from types import SimpleNamespace
import lab_scenario as tv


def player_metrics():
    # N'autoriser que les marqueurs numériques du lecteur et du décodeur.
    out = tv.adb('logcat','-d','-v','brief','NovaTubeQA:I','flutter:I','*:S',check=False)
    allowed = {'view','epoch','open_ms','codec_to_render_ms','dispatch_ms','init_ms',
               'elapsed_ms','elapsed_us','render_ms'}
    result = []
    for line in out.splitlines():
        if 'NovaTubeQA' not in line:
            continue
        name = re.search(r'(?:phase|action)=(decoder_ready|first_render|preview_release|open_screen|preview_to_full|zap_key)\b',line)
        if not name or ('action=' in line and 'outcome=first_frame' not in line):
            continue
        item = {k:int(v) for k,v in re.findall(r'(\w+)=(-?\d+)\b',line) if k in allowed}
        if item:
            result.append(dict(event=name[1],**item))
    return result


def profile(report):
    if not tv.os.environ['ANDROID_SERIAL'].startswith('emulator-') or tv.shell('getprop','ro.build.version.sdk')!='36':
        raise RuntimeError('tv36_required')
    comp=tv.shell('cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN',
                  '-c','android.intent.category.LEANBACK_LAUNCHER',tv.PKG).splitlines()[-1]
    if not comp.startswith(tv.PKG+'/'):
        raise RuntimeError('wrong_component')
    events = []
    original = tv.SimpleHTTPRequestHandler.do_GET
    def record(handler):
        match = re.fullmatch(r'/([AB])/(index\.m3u8|segment[0-9]+\.ts)',handler.path)
        if not match:
            return original(handler)
        row = dict(ch=match[1],kind='manifest' if match[2].endswith('m3u8') else 'segment',begin=tv.CLOCK())
        events.append(row)
        original(handler)
        row['end']=tv.CLOCK()
    tv.SimpleHTTPRequestHandler.do_GET=record

    def press(target,key):
        tv.adb('logcat','-c',check=False)
        start=tv.CLOCK()
        tv.key(key)
        dispatched=tv.elapsed(start)
        result=tv.movement(start,target,30)
        time.sleep(1)
        result['adb_return_s']=dispatched
        for kind in ('manifest','segment'):
            first=next((x for x in events if x['ch']==target and x['begin']>=start and x['kind']==kind), None)
            if first:
                for point in ['begin','end']:
                    if point in first:
                        result[kind+'_'+point+'_s']=round(first[point]-start,4)
        result['android']=player_metrics()
        return result

    out=Path(sys.argv[1])
    def save(name,limit=1):
        try:
            shot=tv.capture()
            if limit<1:
                tv.ImageDraw.Draw(shot).rectangle((0,int(shot.height*limit),shot.width,shot.height),fill='#061413')
            shot.save(out/(name+'.png'))
        except (OSError,tv.subprocess.SubprocessError):
            report.setdefault('capture_errors',[]).append(name)
    def tap(name):
        labels=tv.labels(True)
        if labels=='grid':return False
        for t,x,y in labels:
            if t==name:
                tv.shell('input','tap',str(round(960*x)),str(round(540*y)))
                return True
        return False

    with tv.streams() as evidence:
        tv.start_activity(comp)
        time.sleep(7)
        save('ouverture',.45)
        time.sleep(3)
        state=report['panel']={}
        holder=SimpleNamespace()
        start,cancel=tv.provision(state,holder)
        try:
            if not tv.navigate(start,state,120,holder):
                raise RuntimeError('no_grid')
        finally:
            cancel.set()
        time.sleep(2)
        save('direct')
        report['alpha_before_ok']=bool(evidence['A'])
        report['ok']=press('A',tv.OK)
        if report['ok']['motion_s'] is None:
            raise RuntimeError('no_initial_image')
        rows=report['trials']=[]
        for i in range(20):
            rows.append(press('A',tv.UP) if i%2 else press('B',tv.DOWN))
            if rows[-1]['motion_s'] is None:
                raise RuntimeError('lost_baseline')
        report['state']='complete'
        save('commandes')
        time.sleep(6)
        save('plein-ecran')
        tv.key('KEYCODE_F')
        time.sleep(1)
        save('favori')
        tv.key('KEYCODE_GUIDE')
        time.sleep(3)
        save('guide')
        tv.key('KEYCODE_BACK')
        time.sleep(2)
        tv.key('KEYCODE_BACK')
        time.sleep(2)
        save('retour')
        tv.key('KEYCODE_DPAD_LEFT')
        time.sleep(1)
        save('groupes')
        tv.shell('input','tap','130','52')
        time.sleep(3)
        save('recherche',.91)
        tv.key('KEYCODE_BACK')
        time.sleep(2)
        tv.key('KEYCODE_BACK')
        time.sleep(4)
        save('accueil',.82)
        for word in ('movies','series','favorites','settings'):
            if tap(word):
                time.sleep(3)
                save(word,.74 if word=='settings' else .86)
                tv.key('KEYCODE_BACK')
                time.sleep(3)


if __name__=='__main__':
    data=dict(state='incomplete',bench='Android TV 36 QA / local only')
    try:
        profile(data)
    finally:
        (Path(sys.argv[1])/'lab.json').write_text(json.dumps(data,indent=2)+'\n')
