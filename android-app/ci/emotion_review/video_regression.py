"""Contrôle du redimensionnement à chaque changement de définition sur AVD."""
import json
from pathlib import Path
import sys
import time
from hd_video import marker
from smoke import Smoke, ADD, PLAYLIST_URL


def main():
    serial, folder, profile = sys.argv[1:]
    out = Path(folder)
    s = Smoke(serial, out, profile)
    data = {"profile": profile, "events": []}
    def save():
        (out/'regression.json').write_text(json.dumps(data, indent=2))
    s.resolve_activity()
    s.adb('logcat', '-c')
    s.launch()
    s.ready()
    (out/'slow-source-release').write_text('release')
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
    root = s.wait_labels(('Aperçu vidéo de Emotion QA Direct',))
    area = s.bounds(s.matching(root, ('Aperçu vidéo de Emotion QA Direct',))[0])
    other = s.other_channel_label(root, first)
    centers = [s.center(s.bounds(s.matching(root, (row,))[0])) for row in (first, other)]
    s.wait_labels(('En direct',), timeout=30)
    data['bounds'] = area
    pid = s.require_alive()
    # Quatre vidéos pour éviter la limite de durée de screenrecord en cas de retard.
    for block in range(4):
        handle = s.start_recording(f'zap-{block+1}')
        try:
            for index in range(1+block*5, 6+block*5):
                target = index % 2
                path = ('direct.ts', 'sports.ts')[target]
                before = s.media_count(path)
                start = time.monotonic()
                if profile == 'tv':
                    s.adb('shell', 'input', 'keyevent', 'KEYCODE_DPAD_' + ('DOWN' if target else 'UP'))
                else:
                    x, y = centers[target]
                    s.adb('shell', 'input', 'tap', str(x), str(y))
                success = False
                while time.monotonic()-start < 12:
                    raw = s.adb('exec-out', 'screencap', '-p', binary=True)
                    at = round(1000*(time.monotonic()-start))
                    if marker(raw, area) == target and s.media_count(path) > before and at <= 12000:
                        success = True
                        break
                    time.sleep(.15)
                (out/f'zap-{index:02}.png').write_bytes(raw)
                data['events'].append(dict(index=index, target=target, ok=success,
                                           observedMs=at, sameProcess=s.require_alive() == pid))
                save()
                time.sleep(1)
        finally:
            s.stop_recording(handle)
    s.case('07-preview-fullscreen-back', s.preview_fullscreen_back)
    s.case('11-nouvelle-liste-lente-video', s.first_slow_add_video)
    if s.demo_ready:
        s.case('11b-3000', lambda: s.saved_list_start(
            True, video='parcours-demarrage-liste-enregistree', minimum=3000))
    data['cases'] = []
    for r in s.results:
        fields = {k:r[k] for k in ('case','status','seconds')}
        if r['case']=='11b-3000' and isinstance(r.get('detail'), dict):
            fields['timing'] = {k:v for k,v in r['detail'].items() if k.endswith('Ms')}
        data['cases'].append(fields)
    save()
    if (len(data['cases']) != 3 or any(r['status'] != 'passed' for r in s.results)
            or any(not r['ok'] or not r['sameProcess'] for r in data['events'])):
        sys.exit(1)


if __name__ == '__main__':
    main()
