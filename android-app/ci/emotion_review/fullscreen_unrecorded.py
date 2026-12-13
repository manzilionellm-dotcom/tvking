"""Isoler l'enregistreur. Les contrôles précédents gardent leur résultat."""
import time
import re


def run(c):
    s, data = c.s, c.data
    c.trial(1,'sleep',record=False)
    row=data['trials'][0]
    row['diagnosis']=[]
    def sample(label):
        state=s.adb('shell','dumpsys','window',check=False)
        current=[l for l in state.splitlines() if 'mCurrentFocus=' in l]
        power=s.adb('shell','dumpsys','power',check=False)
        activities=s.adb('shell','dumpsys','activity','activities',check=False)
        resumed=[l for l in activities.splitlines() if 'ResumedActivity' in l]
        layers=s.adb('shell','dumpsys','SurfaceFlinger','--list',check=False)
        raw=c.screen()
        _,preview=c.measure(raw,c.area)
        _,whole=c.measure(raw)
        (c.proof/(label+'.png')).write_bytes(raw)
        obs=dict(phase=label,ms=c.ms(),window=bool(current),focusApp=any(s.package in x for x in current),
                 resumed=any(s.package in x for x in resumed),awake='mWakefulness=Awake' in power,
                 appLayers=sum(s.package in x for x in layers.splitlines()),
                 videoLayers=sum(s.package in x and 'SurfaceView' in x for x in layers.splitlines()),
                 requests=c.counts(),preview=preview,screen=whole)
        row['diagnosis'].append(obs)
        c.save()
        try:
            obs['sameRow']=c.same_row(obs)
        except Exception as exc:
            obs['issue']=type(exc).__name__
        # N'exporter aucun texte du système ou de la source.
        err=s.adb('logcat','-d','-v','brief','*:E',check=False)
        obs['signatures']={k:len(re.findall(k,err,re.I)) for k in (
          'BufferQueue has been abandoned','OutOfMemoryError','Failed to acquire',
          'ImageReader','ANR in','EGL_BAD_SURFACE','Surface is not valid',
          'Fatal Exception','Failed to dequeue','PlatformViewsController')}
        c.logs()
        return preview['marker']==0 and preview['clear'] and obs.get('sameRow')
    ok=sample('without-recording')
    if not ok:
        time.sleep(4)
        ok=sample('without-input')
    # Tentatives de récupération après le verdict initial, sans réinstaller.
    if not ok:
        s.key('KEYCODE_HOME')
        time.sleep(2)
        s.adb('shell','am','start','-n',s.component)
        time.sleep(7)
        ok=sample('resumed-from-home')
    if not ok:
        s.launch()
        time.sleep(10)
        sample('cold-recovery')
    c.save('done')
    return row['passed']
