"""Contrôle du compositeur sans screenrecord. Aucun nom de surface n'est exporté."""
import json
import os
import io
from PIL import Image, ImageChops
from pathlib import Path
import re
import sys
import time
from smoke import Smoke, ADD, FULLSCREEN, PLAYLIST_URL
from hd_video import marker


def collect(s, video, frame, pid, observer=None):
    # La seconde colonne de --latency est l'horodatage de présentation.
    # Les buffers circulaires sont dédoublonnés. Un trou n'est pas attribué
    # au décodeur si le buffer manque ou si le compositeur ne le publie pas.
    def read(*args):
        return s.adb('shell', 'dumpsys', 'SurfaceFlinger', *args, check=False)

    candidates = [x.strip() for x in read('--list').splitlines() if s.package in x]
    layers = [x for x in candidates if 'SurfaceView' in x and not x.startswith('Background')]
    valid = [x for x in layers if re.fullmatch(r'[A-Za-z0-9._ /()@#:\[\]-]+', x)]
    times = [set() for _ in valid]
    # Mesurer également les compteurs par surface, sans conserver de nom
    # de fenêtre ou de couche de l'AVD. Les Android récents ont un @ dans
    # le nom de la couche, d'où l'autorisation explicite ci-dessus.
    read('--timestats', '-clear', '-enable')
    start = time.monotonic()
    polls = []
    long_run = os.getenv('EMOTION_EIGHT_STABILITY') == '1'
    duration = 1800 if long_run else 65
    samples = []
    base_requests = s.media_count('sports.ts')

    def thumb(raw):
        with Image.open(io.BytesIO(raw)) as im:
            return im.convert('RGB').resize((160, 90))

    previous = thumb(frame)
    next_sample = start + 30
    while time.monotonic()-start < duration or (long_run and len(samples) < 60):
        for i, layer in enumerate(valid):
            raw = read('--latency', "'" + layer + "'")
            for row in raw.splitlines():
                parts = row.strip().split()
                if len(parts) != 3 or not all(v.isdigit() for v in parts):
                    continue
                actual = int(parts[1])
                if actual > 0 and actual < 2**63-1:
                    times[i].add(actual)
        polls.append(round(1000*(time.monotonic()-start)))
        if long_run and time.monotonic() >= next_sample:
            image = s.adb('exec-out', 'screencap', '-p', binary=True)
            small = thumb(image)
            delta = ImageChops.difference(small, previous)
            changed = sum(max(rgb) > 28 for rgb in delta.getdata()) / (160*90)
            previous = small
            alive = s.adb('shell', 'pidof', s.package, check=False).strip().split(' ')[0] == pid
            samples.append(dict(t=round(time.monotonic()-start, 3), sameProcess=alive,
                                marker=marker(image, None), changed=round(changed, 5),
                                newRequests=s.media_count('sports.ts') - base_requests))
            if os.environ.get('EMOTION_FOCUS_TEST') == 'long' and alive:
                # Le PID reste local. Lire uniquement les nombres en ko.
                mem = s.adb('shell','dumpsys','meminfo',s.package,check=False)
                for name, pattern in [('rssKb',r'TOTAL RSS:\s*(\d+)'),('pssKb',r'TOTAL PSS:\s*(\d+)')]:
                    match = re.search(pattern, mem)
                    if match:
                        samples[-1][name]=int(match[1])
            if observer is not None:
                observer(samples[-1], image, mem if alive and os.environ.get('EMOTION_FOCUS_TEST') == 'long' else '')
            if len(samples) in (1, 30, 60):
                (s.out/f'surface-check-{len(samples)}.png').write_bytes(image)
            (s.out/'surface-stability.json').write_text(json.dumps(samples))
            next_sample += 30
            if not alive:
                break
        time.sleep(1.0)
    summary = read('--timestats', '-dump')
    read('--timestats', '-disable')
    aggregates = []
    for layer in re.split(r'layerName\s*=\s*', summary)[1:]:
        label = layer.splitlines()[0] if layer else ''
        if s.package not in label or 'SurfaceView' not in label:
            continue
        numbers = {k:float(v) for k,v in re.findall(
            r'\b(totalFrames|averageFPS|droppedFrames|lateAcquireFrames)\s*=\s*([0-9.]+)', layer)}
        section = re.search(r'presentToPresent histogram[^\n]*\n((?:\s*\d+ms=\d+)+)', layer)
        if section:
            numbers['presentMs'] = {k:int(v) for k,v in re.findall(
                r'(\d+)ms=(\d+)', section[1]) if int(v)}
        aggregates.append(numbers)
    # Le premier sondage peut comprendre le début de la transition.
    # Retenir seulement la partie centrale de la fenêtre lors de l'analyse.
    snapshot = s.adb('exec-out', 'screencap', '-p', binary=True)
    (s.out/f'surface-{video}-after.png').write_bytes(snapshot)
    return dict(samples=samples, aggregates=aggregates, pollsMs=polls, matchingLayers=len(layers),
                presentationNs=[sorted(t) for t in times],
                markerBefore=marker(frame, None), markerAfter=marker(snapshot, None))


def main():
    serial, folder, profile = sys.argv[1:]
    out = Path(folder)
    s = Smoke(serial, out, profile)
    data = {}
    def save():
        (out/'surface.json').write_text(json.dumps(data))
    s.resolve_activity()
    (out/'slow-source-release').write_text('release')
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
    s.launch()
    first = s.channels_list()
    s.select((first,), activate=False)
    root = s.wait_labels((first,))
    other = s.other_channel_label(root, first)
    s.select((other,), activate=False)
    s.wait_labels(('En direct',), timeout=40)
    before = s.media_count('sports.ts')
    if profile == 'phone':
        s.select(FULLSCREEN)
    else:
        s.key('KEYCODE_DPAD_CENTER')
    time.sleep(14)
    frame = s.adb('exec-out', 'screencap', '-p', binary=True)
    (out/'surface-1080-before.png').write_bytes(frame)
    data['marker'] = marker(frame, None)
    data['http'] = s.media_count('sports.ts') > before
    save()
    pid = s.require_alive()
    data['full'] = collect(s, 1080, frame, pid)
    data['alive'] = s.require_alive() == pid
    save()
    s.key('KEYCODE_BACK')
    s.wait_labels((other,))
    time.sleep(2)
    raw = s.adb('shell', 'dumpsys', 'media.metrics', check=False)
    # Restreindre l'export aux compteurs numériques du décodeur AVC.
    numbers = []
    for row in raw.splitlines():
        if 'video/avc' not in row or not ('codec' in row or 'player' in row):
            continue
        vals = re.findall(r'([a-zA-Z0-9._-]+)\s*=\s*(-?\d+(?:\.\d+)?)', row)
        counters = {k:float(v) for k,v in vals if re.search(
            r'(?:^|\.)(?:width|height|encoder|frame-rate|frames-(?:total|released|rendered|skipped|dropped)|rendered-frames|dropped-frames|durationUs|video-frames|frames)$', k)}
        if counters:
            numbers.append(counters)
    data['counters'] = numbers
    save()
    if os.getenv('EMOTION_EIGHT_STABILITY') == '1':
        samples = data['full']['samples']
        if len(samples) != 60 or not all(v['sameProcess'] and v['marker'] == 1 for v in samples):
            sys.exit(1)
    if not data['alive'] or not data['http'] or data['marker'] != 1 or data['full']['markerAfter'] != 1:
        sys.exit(1)


if __name__ == '__main__':
    main()

