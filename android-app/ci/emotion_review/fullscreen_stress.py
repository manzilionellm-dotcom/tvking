"""Perturbations et boutons, séparés de la lecture continue et des dix retours."""
import time
from smoke import RETRY


def run(c):
    s, proof, data = c.s, c.proof, c.data
    data['buttons'] = {}
    def recenter():
        s.launch()
        line = s.channels_list()
        s.select((line,), activate=False)
        s.wait_labels(('En direct',),timeout=40)
        c.pid = s.require_alive()

    for i, case in enumerate(('early','double','cancel','rapid','sleep','network'),1):
        try:
            if i>1 and not data['trials'][-1].get('backOk'):
                recenter()
            c.trial(i,case)
        except Exception as e:
            data['trials'][-1]['issue']=type(e).__name__
            c.save()
    def favorite(row):
        s.select(('Ajouter aux favoris',))
        s.wait_labels(('Retirer des favoris',),timeout=20)
        row['changed']=True
        (proof/'fav-on.png').write_bytes(c.screen())
        s.launch()
        root=s.wait_labels(('Retirer des favoris',),timeout=35)
        (proof/'fav-restored.png').write_bytes(c.screen())
        row['sameSelection']=bool(s.matching(root,('Aperçu vidéo de Emotion QA Direct',)))
        return row['sameSelection']

    def retry(row):
        c.act(row,'sports')
        s.wait_labels(('Aperçu vidéo de Emotion QA Sports',),timeout=20)
        flag = c.out/'qa-withhold-direct'
        flag.touch()
        try:
            c.act(row,'direct')
            s.wait_labels(RETRY, timeout=40)
            row['failures']=s.http_count('direct.ts',503)
            (proof/'retry-before.png').write_bytes(c.screen())
        finally:
            flag.unlink(missing_ok=True)
        start=c.counts()
        row['t0']=c.ms()
        s.select(RETRY)
        ok=c.observed(row,'retry',c.ms(),0)
        row['directRequests']=c.counts()[0]-start[0]
        row['sportsRequests']=c.counts()[1]-start[1]
        return bool(ok and row['failures'] and row['directRequests']>0 and not row['sportsRequests'])

    for i, fn in enumerate([favorite,retry],7):
        row = dict(i=i,passed=False)
        data['buttons'][fn.__name__]=row
        c.save(fn.__name__)
        rec=None
        try:
            recenter()
            rec=s.start_recording(fn.__name__,limit=150)
            row['passed']=fn(row)
        except Exception as e:
            row['issue']=type(e).__name__
        finally:
            c.save()
            if rec:
                movie=s.stop_recording(rec)
                (c.out/movie).replace(proof/movie)
    c.logs()
    c.save('done')
    return all(r['passed'] for r in data['trials']+list(data['buttons'].values()))
