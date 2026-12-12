"""Essai 8 sur AVD vierge. Chronos hôte ADB, aucune télémétrie client."""
import io
import json
from pathlib import Path
import sys
import time
from PIL import Image, ImageStat
from smoke import Smoke, FULLSCREEN


def marker(raw, bounds):
    im = Image.open(io.BytesIO(raw)).convert('RGB')
    if bounds:
        im = im.crop(bounds)
    w, h = im.size
    r, g, b = ImageStat.Stat(im.crop((w*46//100, h*46//100, w*54//100, h*54//100))).mean
    if b > 155 and r > 155 and g < 95:
        return 1
    if b > 155 and g > 155 and r < 95:
        return 0
    return None


def main():
    serial, folder, profile = sys.argv[1:]
    out = Path(folder)
    s = Smoke(serial, out, profile)
    data = {'profile': profile, 'clock': 'host, ADB + screencap included', 'events': []}

    def save():
        (out/'hd.json').write_text(json.dumps(data, indent=2))

    def observe(label, target, area, action):
        # La fin de la première capture conforme est une borne supérieure.
        # Aucune extrapolation quand le délai de 12 s est dépassé.
        expected = ['direct.ts', 'sports.ts'][target]
        before = s.media_count(expected)
        start = time.monotonic()
        action()
        event = {'label': label, 'channel': target, 'firstSeenMs': None, 'samples': 0}
        while time.monotonic()-start < 12:
            raw = s.adb('exec-out', 'screencap', '-p', binary=True)
            at = round((time.monotonic()-start)*1000)
            event['samples'] += 1
            if marker(raw, area) == target and s.media_count(expected) > before and at <= 12000:
                event['firstSeenMs'] = at
                break
            time.sleep(.15)
        if label in ('start', 'zap01', 'zap02', 'fullscreen') or not event['firstSeenMs']:
            (out/f'hd-{label}.png').write_bytes(raw)
        data['events'].append(event)
        save()
        s.require_alive()
        return event['firstSeenMs'] is not None

    s.resolve_activity()
    data['stage'] = 'import'
    save()
    s.import_list()
    first = s.channels_list()
    s.select((first,), activate=False)
    root = s.wait_labels(('Aperçu vidéo de Emotion QA Direct',))
    area = s.bounds(s.matching(root, ('Aperçu vidéo de Emotion QA Direct',))[0])
    other = s.other_channel_label(root, first)
    centers = [s.center(s.bounds(s.matching(root, (row,))[0])) for row in (first, other)]
    data.update(stage='start', bounds=area)
    s.adb('shell', 'am', 'force-stop', s.package)
    observe('start', 0, area, lambda: s.adb('shell', 'am', 'start', '-n', s.component))
    s.ready()
    s.select((first,), activate=False)
    data['stage'] = 'zap'
    save()
    record = s.start_recording('hd-zap')
    try:
        for i in range(1, 21):
            target = i % 2
            def change():
                if profile == 'tv':
                    s.adb('shell', 'input', 'keyevent', 'KEYCODE_DPAD_' + ('DOWN' if target else 'UP'))
                else:
                    x, y = centers[target]
                    s.adb('shell', 'input', 'tap', str(x), str(y))
            ok = observe(f'zap{i:02}', target, area, change)
            if not ok:
                # Ne pas décaler les 19 essais suivants si une touche a été perdue.
                s.select(((first, other)[target],), activate=False)
            time.sleep(1.0)
    finally:
        s.stop_recording(record)
    s.select((other,), activate=False)
    s.wait_labels(('En direct',), timeout=30)
    if profile == 'phone':
        root = s.wait_labels(FULLSCREEN)
        x, y = s.center(s.bounds(s.matching(root, FULLSCREEN)[0]))
    def activate():
        if profile == 'phone':
            s.adb('shell', 'input', 'tap', str(x), str(y))
        else:
            s.adb('shell', 'input', 'keyevent', 'KEYCODE_DPAD_CENTER')
    data['stage'] = 'fullscreen'
    record = s.start_recording('hd-full')
    try:
        observe('fullscreen', 1, None, activate)
        pid = s.require_alive()
        data['samples'] = []
        start = time.monotonic()
        for i in range(12):
            time.sleep(max(0, start+5*(i+1)-time.monotonic()))
            raw = s.adb('exec-out', 'screencap', '-p', binary=True)
            data['samples'].append({'ms': round((time.monotonic()-start)*1000),
                                    'sameProcess': s.require_alive() == pid,
                                    'marker': marker(raw, None)})
            save()
        s.key('KEYCODE_BACK')
        root = s.wait_labels((other,))
        data.update(returnSelected=s.matching(root, (other,))[0].get('selected') == 'true',
                    returnedAlive=s.require_alive() == pid)
    finally:
        s.stop_recording(record)
    data['stage'] = 'slow'
    save()
    try:
        data['slow'] = s.first_slow_add_video()
    except Exception as exc:
        data['slowFailure'] = type(exc).__name__
        save()
        raise
    data['stage'] = 'done'
    save()


if __name__ == '__main__':
    main()
