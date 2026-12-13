"""Contrôles complémentaires, uniquement sur deux sources de l'AVD."""
import time
from hd_video import marker


def run(c):
    s, data, proof = c.s, c.data, c.proof
    data['cold'], data['ui'] = [], []
    c.save('cold')
    for i in range(1, 21):
        s.adb('shell', 'am', 'force-stop', s.package)
        before = s.media_count('direct.ts')
        start = time.monotonic()
        s.adb('shell', 'am', 'start', '-n', s.component)
        first = None
        while time.monotonic() - start < 12:
            raw = c.screen()
            at = round(1000*(time.monotonic()-start))
            if marker(raw,c.area) == 0 and s.media_count('direct.ts') > before and at <= 12000:
                first = at
                break
            time.sleep(.15)
        data['cold'].append(dict(i=i, firstSeenMs=first))
        if i==1 or first is None:
            (proof/('cold-%02d.png'%i)).write_bytes(raw)
        c.save()
        s.require_alive()

    def test(name, fn):
        c.save(name)
        s.case(name, fn)
        r = s.results[-1]
        val = {k:r[k] for k in ('case','status','seconds') if k in r}
        if isinstance(r.get('detail'),dict):
            val['ms'] = {k:v for k,v in r['detail'].items()
                         if k.endswith('Ms') and isinstance(v,(int,float))}
        data['ui'].append(val)
        c.save()

    test('registered', lambda:s.saved_list_start(True, minimum=2))
    if c.tv:
        test('columns', s.channels_layout)
    else:
        for size in (320,390):
            test('layout-%d'%size, lambda:s.channels_layout(size))
        test('landscape', s.phone_landscape_locked)
    test('refresh', s.home_refresh)
    for i, name in enumerate(('direct','movies','series','sports','lists')):
        test(name, lambda:s.destination(i))
    test('menu', s.pinned_menu)
    test('background',lambda:s.resume(loaded=True))
    for kind in ('film','episode'):
        test('play-'+kind,lambda:s.playback(kind))
    test('import-retry',s.import_failure_retry)
    c.save('done')
    return (all(x['firstSeenMs'] is not None for x in data['cold']) and
            all(x['status']=='passed' for x in data['ui']))
