"""Trente minutes à partir d'une mire claire et animée. Aucun enregistreur."""
import json
import re
import time
from pathlib import Path
from surface_eight import collect


def run(c):
    s, proof, data = c.s, c.proof, c.data
    c.save('before-long')
    row = dict(i=1)
    data['trials'].append(row)
    if not c.observed(row, 'sports', c.act(row,'sports'), 1):
        return False
    before = c.counts()
    t = c.act(row,'ok')
    if not c.observed(row,'opening',t,1,full=True):
        return False
    time.sleep(4)
    raw = c.screen()
    (proof/'first.png').write_bytes(raw)
    _, marker = c.measure(raw)
    row.update(first=marker, requests=c.counts())
    if not marker['clear'] or marker['marker']!=1 or c.counts()[1]<=before[1]:
        c.save('no-start')
        return False
    c.logs()
    data['startMs'] = c.ms()
    c.save('measuring')
    # La sonde réutilisée appartient à l'AVD et mesure le compositeur.
    # Son nom historique n'intervient ni dans le choix, ni dans l'installation de l'APK.
    result = collect(s,1080,raw,c.pid)
    duration = c.ms()-data['startMs']
    data['windowMs']=duration
    (proof/'surface.json').write_text(json.dumps(result))
    for f in c.out.glob('surface-*.png'):
        f.replace(proof/f.name)
    samples = result['samples']
    last = c.screen()
    _, summary = c.measure(last)
    (proof/'last.png').write_bytes(last)
    data.update(last=summary,requestDelta=c.counts()[1]-before[1],
                sampleCount=len(samples), motionSamples=sum(x['changed']>.005 for x in samples))
    # Preuve de fin avant Retour. Aucun logcat brut ni nom de processus.
    status = s.adb('shell','dumpsys','activity','exit-info',s.package,check=False)
    data['exitCodeHints'] = [int(x) for x in re.findall(r'\breason=(\d+)',status)[:4]]
    crash=s.adb('logcat','-d','-b','crash',check=False)
    data['packageInCrashBuffer']=s.package in crash
    data['oomHint']=s.package in crash and 'OutOfMemoryError' in crash
    data['nativeFaultHint']=s.package in crash and 'signal ' in crash
    c.save()
    if samples and samples[-1]['sameProcess']:
        c.s.key('KEYCODE_BACK')
    c.logs()
    # Compteurs du système sans identifiant de session, d'appareil ni adresse.
    raw = s.adb('shell','dumpsys','media.metrics',check=False)
    data['avcCounters']=[]
    for line in raw.splitlines():
        if 'video/avc' not in line:
            continue
        fields = re.findall(r'([a-zA-Z0-9._-]+)\s*=\s*(-?\d+(?:\.\d+)?)',line)
        numeric = {k:float(v) for k,v in fields if re.search(
            r'(?:^|\.)(?:width|height|encoder|frame-rate|frames-(?:total|released|rendered|skipped|dropped)|rendered-frames|dropped-frames|durationUs|video-frames|frames)$', k)}
        if numeric:
            data['avcCounters'].append(numeric)
    c.save('done')
    return (duration>=1800000 and len(samples)>=60 and
            all(x['marker']==1 and x['sameProcess'] for x in samples) and
            summary['marker']==1 and summary['clear'] and c.pid==s.require_alive())
