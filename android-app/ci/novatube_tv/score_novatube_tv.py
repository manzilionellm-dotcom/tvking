"""Contrôle optique du parcours NovaTube MAX TV, sans accès réseau.

Pour une TV physique
    python3 read_display_capture.py dalle.mkv trames.csv
    python3 score_novatube_tv.py tv gestes.csv trames.csv
Pour les mesures isolées de la CI
    python3 score_novatube_tv.py emulator lab.json

Voir MESURES-MAX.md pour les horloges et les colonnes du fichier des gestes.
"""
import argparse
import csv
import json
import math
import statistics
from bisect import bisect_left
from pathlib import Path


def summarize(rows, key):
    values = sorted(x[key] for x in rows if x.get(key) is not None)
    rank = math.ceil(.95 * len(rows))
    return dict(attempts=len(rows), failures=len(rows)-len(values),
                median_success_s=statistics.median(values) if values else None,
                p95_s=values[rank-1] if 0 < rank <= len(values) else None)


def first_pair(samples, target, gap_limit=math.inf):
    """Le premier compteur n'est crédité qu'après une avance confirmée."""
    if target not in ('A','B'):
        raise ValueError('Mire inconnue')
    result = dict(first_s=None, confirmed_s=None)
    previous = None
    last = -math.inf
    for t, ch, n in samples:
        if not math.isfinite(t) or t < 0 or t <= last:
            raise ValueError('Horodatage invalide')
        if t-last > gap_limit:
            previous = None
        last = t
        if ch != target or not isinstance(n, int) or not 0 <= n < 2**20:
            previous = None
            continue
        if previous is not None and 0 < (n-previous[1]) % (1 << 20) < (1 << 19):
            result.update(first_s=previous[0], confirmed_s=t)
            break
        if previous is None or n != previous[1]:
            previous = (t,n)
    return result


def group(items):
    return {kind: {k:summarize([r for r in items if r['kind']==kind], k)
                   for k in ('first_s','confirmed_s')}
            for kind in sorted(set(r['kind'] for r in items))}


def emulator(data):
    if data['device'] != 'Android TV emulator' or data['package']!='com.sevenmotion.novatube.tv':
        raise ValueError('Banc ou package inattendu')
    items = []
    for kind, field in [('cold','cold'),('zap','zaps')]:
        for idx,r in enumerate(data.get(field, []),1):
            motion = first_pair(r.get('samples',[]),r.get('target','A'))
            if (motion['first_s'] != r.get('first_confirmed_frame_s') or
                    motion['confirmed_s'] != r.get('motion_s')):
                raise ValueError(f'Résultat non reproductible pour {kind} {idx}')
            items.append(dict(kind=kind, id=idx, preview=r.get('media_before_ok'), **motion))
    return dict(bench='emulator', version=data['version'], state=data['state'],
                observations=items, summary=group(items))


def physical(events, frames):
    times = [float(f['capture_pts_s']) for f in frames]
    dt = [b-a for a,b in zip(times,times[1:])]
    if not dt or min(dt)<=0 or not all(map(math.isfinite,times)):
        raise ValueError('PTS invalides')
    interval = statistics.median(dt)
    if interval > .0405:
        raise ValueError('Capture trop lente pour les mires à 25 Hz')
    gap = 1.5 * interval + .001
    def samples(begin, end):
        for i in range(bisect_left(times,begin),bisect_left(times,end)):
            f = frames[i]
            valid = f['status']=='ok'
            yield (times[i]-begin, f['channel'] if valid else None,
                   int(f['source_frame']) if valid else None)

    ids = set()
    items = []
    last_end = -math.inf
    for e in events:
        key,kind,ch = e['id'],e['kind'],e['channel']
        if not key or key in ids or kind not in ('cold','zap','wake','reconnect','panel'):
            raise ValueError('Geste absent, inconnu ou dupliqué')
        ids.add(key)
        start,stop = float(e['start_s']),float(e['end_s'])
        if not times[0] <= start < stop <= times[-1]+interval+1e-6 or start<last_end:
            raise ValueError('Fenêtre hors capture ou gestes superposés')
        last_end = stop
        pre = list(samples(max(times[0],start-.5),start))
        seq = list(samples(start,stop))
        if not seq:
            raise ValueError('Fenêtre sans image')
        issue = None
        if (seq[0][0]>gap or stop-start-seq[-1][0]>gap or
                any(b[0]-a[0]>gap for a,b in zip(seq,seq[1:]))):
            issue = 'capture_gap'
        elif kind in ('cold','zap','panel') and any(c==ch for _,c,_ in pre):
            issue = 'target_already_visible'
        elif kind=='zap' and first_pair(pre, 'A' if ch=='B' else 'B', gap)['first_s'] is None:
            issue = 'no_moving_baseline'
        observed = first_pair(seq,ch,gap)
        if issue:
            observed = dict(first_s=None,confirmed_s=None)
        result = dict(id=key,kind=kind,issue=issue,**observed)
        if kind=='panel':
            origin = float(e['validated_s'])
            grid = float(e['grid_s']) if e.get('grid_s') else None
            ack = float(e['ack_s']) if e.get('ack_s') else None
            if (not times[0]<=origin<=start or (grid is not None and not origin<=grid<=start)
                    or (ack is not None and not origin<=ack<=times[-1])):
                raise ValueError('Chronologie du panel incohérente')
            if grid is None:
                result.update(first_s=None, confirmed_s=None, issue='no_grid')
            ok = grid is not None and e.get('without_refresh')=='1' and result['first_s'] is not None
            result.update(ack_s=None if ack is None else ack-origin,
                          grid_s=None if grid is None else grid-origin,
                          usable_s=grid-origin if ok else None)
        items.append(result)
    if not items:
        raise ValueError('Relevé vide')
    panels = [r for r in items if r['kind']=='panel']
    return dict(bench='external_capture', observations=items,summary=group(items),
                panel={k:summarize(panels,k) for k in ('ack_s','grid_s','usable_s')})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['emulator','tv'])
    parser.add_argument('input',type=Path)
    parser.add_argument('frames',nargs='?',type=Path)
    args = parser.parse_args()
    if args.mode=='emulator':
        data = emulator(json.loads(args.input.read_text()))
    elif not args.frames:
        parser.error('trames.csv manquant')
    else:
        with args.input.open() as a, args.frames.open() as b:
            data = physical(csv.DictReader(a),list(csv.DictReader(b)))
    print(json.dumps(data,indent=2,allow_nan=False))


if __name__=='__main__':
    main()
