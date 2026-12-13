"""Deux échecs à expliquer. Conserver capture et requêtes sans données client."""
import traceback
import json


def run(c):
    s, data = c.s, c.data
    data['vod'] = []
    for kind in ('film','episode'):
        path=kind+'.mp4'
        row=dict(case=kind,passed=False)
        data['vod'].append(row)
        c.save(kind)
        before=s.media_count(path)
        rec=s.start_recording(kind,limit=135)
        try:
            s.playback(kind)
            row['passed']=True
        except Exception as exc:
            row['error']=type(exc).__name__
            row['trace']=[[r.name,r.lineno] for r in traceback.extract_tb(exc.__traceback__)]
        finally:
            row['requests']=s.media_count(path)-before
            movie=s.stop_recording(rec)
            (c.out/movie).replace(c.proof/movie)
            for file in c.out.glob('playback-'+kind+'*.png'):
                file.replace(c.proof/file.name)
            stats=c.out/('playback-'+kind+'-observations.json')
            if stats.exists():
                row['images']=json.loads(stats.read_text())
            (c.proof/(kind+'-terminal.png')).write_bytes(c.screen())
            c.logs()
    c.save('done')
    return all(row['passed'] for row in data['vod'])
