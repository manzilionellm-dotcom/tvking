"""Test a signed handset APK with a local Xtream fixture and real touch input."""
import contextlib
import http.server
import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET

sys.path.insert(0, os.fspath(pathlib.Path('lab/android-app/test/perf').resolve()))
import clipboard_matrix as harness
from clock_frame import clock
import fast_ui

PROOF = pathlib.Path('proof')
ROOT = harness.ROOT
TITLE = 'QA seek movie'
STREAMS = []
RESULT = {}
FAST_UI = False


def trace(kind, **values):
    with (PROOF / 'ui-events.jsonl').open('a') as output:
        output.write(json.dumps({'at': round(time.monotonic(), 3),
                                 'kind': kind, **values}) + '\n')


class Provider(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        uri = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(uri.query)
        action = query.get('action', [''])[0]
        if uri.path == '/get.php':
            self.reply(884, b'', 'text/plain')
        elif uri.path == '/player_api.php':
            ids = {'category_id': '3', 'category_name': 'QA movies'}
            movie = {'stream_id': 781, 'stream_type': 'movie', 'name': TITLE,
                     'category_id': '3', 'container_extension': 'm3u8', 'added': '1796000000'}
            actions = {
                '': {'user_info': {'auth': 1, 'status': 'Active', 'allowed_output_formats': ['ts', 'm3u8']},
                     'server_info': {'url': '127.0.0.1', 'port': '18223', 'server_protocol': 'http'}},
                'get_live_categories': [{'category_id': '1', 'category_name': 'QA live'}],
                'get_live_streams': [{'stream_id': 1, 'stream_type': 'live', 'name': 'QA live', 'category_id': '1'}],
                'get_vod_categories': [ids], 'get_vod_streams': [movie], 'get_vod_info': {'info': {'name': TITLE}, 'movie_data': movie},
            }
            self.reply(200, json.dumps(actions.get(action, [])).encode(), 'application/json')
        elif uri.path.endswith('/781.m3u8'):
            STREAMS.append(uri.path)
            self.reply(200, pathlib.Path('fixture/movie.m3u8').read_bytes(), 'application/vnd.apple.mpegurl')
        elif re.fullmatch(r'/movie/qa/test/part\d+\.ts', uri.path):
            filename = uri.path.rsplit('/', 1)[1]
            STREAMS.append(filename)
            self.reply(200, pathlib.Path('fixture', filename).read_bytes(), 'video/mp2t')
        else:
            self.reply(404, b'', 'text/plain')

    def reply(self, status, body, mime):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            self.wfile.write(body)


def ui():
    started = time.monotonic()
    try:
        if FAST_UI:
            raw = fast_ui.capture(harness.adb)
        else:
            harness.labels()
            raw = harness.adb('shell', 'cat', '/sdcard/qa.xml', check=False)
        tree = ET.fromstring(raw)
        trace('ui', fast=FAST_UI, seconds=round(time.monotonic()-started, 3),
              labels=[label(node).strip() for node in tree.iter('node')
                      if label(node).strip()])
        return tree
    except (subprocess.TimeoutExpired, ET.ParseError):
        trace('ui_unavailable', fast=FAST_UI,
              seconds=round(time.monotonic()-started, 3))
        return None


def label(node):
    return node.get('text', '') + '\n' + node.get('content-desc', '')


def control(tree, pattern):
    if tree is None:
        return None
    parents = {child: parent for parent in tree.iter() for child in parent}
    matches = []
    for node in tree.iter('node'):
        if not re.search(pattern, label(node), re.I):
            continue
        target = node
        while target is not None and target.get('clickable') != 'true':
            target = parents.get(target)
        if target is not None and target.get('enabled') != 'false':
            bounds = [int(x) for x in re.findall(r'\d+', target.get('bounds', ''))]
            if len(bounds) == 4 and bounds[2] > bounds[0] and bounds[3] > bounds[1]:
                matches.append((bounds, target))
    return min(matches, key=lambda match: (match[0][2]-match[0][0])*(match[0][3]-match[0][1])) if matches else None


def touch(match):
    (l, t, r, b), node = match
    trace('touch', label=label(node).strip(), x=(l+r)//2, y=(t+b)//2)
    harness.adb('shell', 'input', 'tap', str((l+r)//2), str((t+b)//2))


def tap(label_pattern, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        match = control(ui(), label_pattern)
        if match:
            touch(match)
            return
    raise RuntimeError(f'Cannot find clickable control {label_pattern!r}')


def open_fixture_movie(timeout=190):
    global FAST_UI
    # The import can open Live asynchronously and rotate the phone. A tap is
    # not a successful navigation: inspect and follow the resulting screen.
    deadline = time.monotonic() + timeout
    movies = r'(?:^|\n)(?:Movies|Films)(?:\n|$)'
    play = r'(?:^|\n)(?:Play|Lecture|Lire)(?:\n|$)'
    previous = None
    counts = {}
    history = []
    movie_requested = False
    while time.monotonic() < deadline:
        if any(item.endswith('.ts') for item in STREAMS):
            print('Checkpoint: movie media requested', flush=True)
            return
        if movie_requested:
            # Après Lecture, attendre le média sans retoucher un éventuel
            # bouton Play provisoire du lecteur encore en préparation.
            time.sleep(.1)
            continue
        tree = ui()
        if tree is None:
            continue
        labels = [label(n).strip() for n in tree.iter('node') if label(n).strip()]
        if any(re.search(movies, value, re.I) for value in labels) and 'Series' in labels and 'Settings' in labels:
            state, match = 'home', control(tree, movies)
        elif any(re.search(r'(?:^|\n)QA Live(?:\n|$)', value, re.I) for value in labels):
            state, match = 'live', None
        elif any(TITLE.lower() in value.lower() for value in labels) and control(tree, play):
            state, match = 'movie_detail', control(tree, play)
        elif any(TITLE.lower() in value.lower() for value in labels):
            state, match = 'movie_catalogue', control(tree, re.escape(TITLE))
        elif any('QA movies' in value for value in labels):
            state, match = 'movie_category', control(tree, 'QA movies')
        else:
            state, match = 'transition', None
        root = next(tree.iter('node'), None)
        bounds = tuple(match[0]) if match else (root.get('bounds') if root is not None else '')
        signature = (state, tree.get('rotation'), bounds)
        history.append({'at': round(time.monotonic(), 2), 'state': state, 'signature': signature, 'labels': labels})
        (PROOF / 'navigation.json').write_text(json.dumps(history, indent=2))
        (PROOF / f'nav-{state}.xml').write_bytes(ET.tostring(tree))
        # Two independent UI dumps must agree on orientation and target bounds.
        if signature != previous:
            previous = signature
            continue
        if state == 'transition' or (state != 'live' and match is None):
            continue
        counts[signature] = counts.get(signature, 0) + 1
        if counts[signature] > 3:
            raise RuntimeError(f'Navigation did not leave {signature}: {labels}')
        print(f'Checkpoint: navigating {signature}', flush=True)
        if state == 'live':
            harness.adb('shell', 'input', 'keyevent', 'KEYCODE_BACK')
        else:
            # Le film commence dès Lecture : ne pas lancer ensuite le dump
            # CLI qui attendrait le masquage de ses commandes animées.
            if state == 'movie_detail':
                FAST_UI = True
            touch(match)
            if state == 'movie_detail':
                movie_requested = True
        previous = None
    raise RuntimeError(f'Movie playback not reached: {history[-1] if history else None}')


def reveal_movie_controls(tree):
    root = next(tree.iter('node'), None)
    bounds = [int(x) for x in re.findall(r'\d+', root.get('bounds', ''))] if root is not None else []
    if len(bounds) != 4:
        return False
    l, t, r, b = bounds
    trace('reveal_controls', x=(l+r)//2, y=t+(b-t)//3)
    harness.adb('shell', 'input', 'tap', str((l+r)//2), str(t+(b-t)//3))
    return True


def wait_for_movie_progress(minimum=8, timeout=35):
    # Le noir a été observé après une pause à 8 s, puis un saut à 18 s.
    # Attendre le temps réellement affiché, avec le bouton Pause présent,
    # reproduit cette lecture préalable sans figer une durée de sommeil.
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        tree = ui()
        if tree is None:
            continue
        pause = control(tree, r'(?:^|\n)Pause(?:\n|$)')
        value = timeline_value(tree)
        if value is not None:
            last = value
            if pause is not None and value[0] >= minimum:
                trace('minimum_playback', position=value[0], duration=value[1], minimum=minimum)
                return value[0]
        # Le masquage après 5 s est normal pendant la lecture. Révéler les
        # commandes via l'image laisse le film avancer ; on ne clique pas Play.
        if pause is None:
            reveal_movie_controls(tree)
    raise RuntimeError(f'Movie did not play to {minimum}s before pause: {last}')


def pause_movie(timeout=35):
    deadline = time.monotonic() + timeout
    revealed = False
    clicked = False
    while time.monotonic() < deadline:
        tree = ui()
        if tree is None:
            continue
        play = control(tree, r'(?:^|\n)(?:Play|Lecture|Lire)(?:\n|$)')
        pause = control(tree, r'(?:^|\n)Pause(?:\n|$)')
        if clicked and play is not None and pause is None:
            return
        if pause is not None and not clicked:
            position = timeline_value(tree)
            if position is None or position[0] < 8:
                continue
            touch(pause)
            clicked = True
            RESULT['pause_button_clicked'] = True
            RESULT['position_seen_before_pause'] = position[0]
        elif play is None and not revealed and not clicked:
            root = next(tree.iter('node'), None)
            bounds = [int(x) for x in re.findall(r'\d+', root.get('bounds', ''))] if root is not None else []
            if len(bounds) == 4:
                l, t, r, b = bounds
                trace('reveal_controls', x=(l+r)//2, y=t+(b-t)//3)
                harness.adb('shell', 'input', 'tap', str((l+r)//2), str(t+(b-t)//3))
                revealed = True
    raise RuntimeError('Movie did not reach paused state via its Pause button')


def assert_paused():
    tree = ui()
    assert control(tree, r'(?:^|\n)(?:Play|Lecture|Lire)(?:\n|$)') is not None, 'Pause was not preserved after seek'


def seek_thumb(tree):
    assert tree is not None, 'Movie controls unavailable before drag'
    seekbar = next((node for node in tree.iter('node')
                    if node.get('class') == 'android.widget.SeekBar'), None)
    assert seekbar is not None, 'Movie seek thumb unavailable'
    l, t, r, b = map(int, re.findall(r'\d+', seekbar.get('bounds')))
    trace('seek_thumb', bounds=[l, t, r, b], center=[(l+r)//2, (t+b)//2])
    return ((l+r)//2, (t+b)//2)


def snapshot(name):
    (PROOF / f'{name}.png').write_bytes(harness.adb('exec-out', 'screencap', '-p', timeout=45))
    tree = ui()
    if tree is not None:
        (PROOF / f'{name}.xml').write_bytes(ET.tostring(tree))


def timeline_value(tree):
    if tree is None:
        return None
    for node in tree.iter('node'):
        match = re.search(r'(\d+:\d\d)\s*/\s*(\d+:\d\d)', label(node))
        if match:
            seconds = lambda value: sum(int(p) * 60 ** i for i, p in enumerate(reversed(value.split(':'))))
            return (seconds(match[1]), seconds(match[2]))
    return None


def timeline(timeout=30, accept=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = timeline_value(ui())
        if value is not None and (accept is None or accept(value[0])):
            return value
    raise ValueError('Movie timeline unavailable')


def assert_frame(name, expected):
    frame = PROOF / f'{name}.png'
    deadline = time.monotonic() + 45
    last = None
    while time.monotonic() < deadline:
        frame.write_bytes(harness.adb('exec-out', 'screencap', '-p', timeout=45))
        try:
            last = clock(frame)
            if abs(last - expected) <= 1:
                RESULT.setdefault('optical_seconds', {})[name] = last
                return
        except ValueError:
            pass
        time.sleep(.3)
    raise AssertionError(f'{name} film frame={last} but player position={expected}')


def surface_summary(logs):
    # Diagnostic seulement : une génération unique ne prouve pas une image.
    # Les assertions optiques restent l'arbitre du résultat de la lecture.
    codecs = {}
    events = []
    for line in logs.splitlines():
        match = re.search(r'\s(\d+)\s+\d+\s+\w\s+MediaCodec:\s+\[([^]]+)\] setting surface generation to (\d+)', line)
        if match:
            pid, codec, generation = match.groups()
            entry = codecs.setdefault((pid, codec), {'pid': int(pid), 'codec': codec, 'generations': []})
            if int(generation) not in entry['generations']:
                entry['generations'].append(int(generation))
        if re.search(r'surface generation to|remote graphic buffer migration|receiving stale buffer|outputBuffer -- buffers from old generation|queueBuffer failed|rendring output error|rendering output error', line):
            events.append(line)
    return {'codecs': list(codecs.values()), 'events': events}


def run():
    global FAST_UI
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 18223), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    harness.adb('reverse', 'tcp:18223', 'tcp:18223')
    harness.build_clip()
    fast_ui.install(harness.adb)
    harness.start()
    assert harness.tap_label(r'(?:^|\n)(?:M3U|Xtream Codes)(?:\n|$)', 90), 'No free setup'
    RESULT['free_setup_opened'] = True
    print('Checkpoint: free setup opened', flush=True)
    snapshot('01-setup')
    harness.adb('shell', 'am', 'force-stop', harness.PKG)
    harness.preload(harness.VALID)
    harness.start()
    open_fixture_movie()
    # Le dump CLI attend une seconde sans événement d'accessibilité. Le
    # compteur du film l'en empêche jusqu'au masquage des commandes à 5 s.
    # Ici on capture le même arbre sans cette attente, puis on clique toujours
    # sur les vraies coordonnées observées. Les assertions restent identiques.
    FAST_UI = True
    RESULT['playing_before_pause'] = wait_for_movie_progress()
    print(f"Checkpoint: movie playing at {RESULT['playing_before_pause']}s before pause", flush=True)
    pause_movie()
    print('Checkpoint: movie paused', flush=True)
    before, duration = timeline()
    assert duration == 90, (before, duration)
    assert before >= 8, before
    RESULT.update(duration=duration, paused=before)
    snapshot('02-paused')
    assert_frame('02-paused', before)
    tap(r'\+10\s*s', 12)
    forward, _ = timeline(accept=lambda value: value == min(before + 10, duration))
    assert forward == min(before + 10, duration), (before, forward)
    RESULT['forward'] = forward
    snapshot('03-forward')
    assert_frame('03-forward', forward)
    assert_paused()
    forward_thumb = seek_thumb(ui())
    tap(r'[−-]10\s*s', 12)
    backward, _ = timeline(accept=lambda value: value == before)
    assert backward == before, (before, backward)
    RESULT['backward'] = backward
    snapshot('04-back')
    assert_frame('04-back', backward)
    assert_paused()
    # Flutter expose le pouce de 48 px comme SeekBar, pas la piste entière.
    # Les deux positions déjà prouvées par l'image donnent son échelle réelle.
    # On part du pouce courant et on vise 75 % sans aucune coordonnée en dur.
    tree = ui()
    backward_thumb = seek_thumb(tree)
    assert forward > backward and forward_thumb[1] == backward_thumb[1], 'Unstable seek geometry'
    pixels_per_second = (forward_thumb[0]-backward_thumb[0]) / (forward-backward)
    assert pixels_per_second > 0, 'Seek thumb did not advance with movie position'
    drag_start = backward
    if before != 8:
        # Si la VM a traité Pause après la seconde visée, établir quand même
        # le cas exact 8→18. Le zéro borné donne une origine sans fraction
        # inconnue ; chaque déplacement intermédiaire reste vérifié en pixels.
        zero = backward
        while zero > 0:
            previous_zero = zero
            tap(r'[−-]10\s*s', 12)
            zero, _ = timeline(accept=lambda value: value == max(previous_zero - 10, 0))
            snapshot(f'04-reset-{zero}')
            assert_frame(f'04-reset-{zero}', zero)
            assert_paused()
        zero_thumb = seek_thumb(ui())
        eight_x = round(zero_thumb[0] + pixels_per_second * 8.3)
        trace('set_eight', zero_thumb=zero_thumb, pixels_per_second=pixels_per_second,
              target_x=eight_x, target_seconds=8.3)
        harness.adb('shell', 'input', 'tap', str(eight_x), str(zero_thumb[1]))
        eight, _ = timeline(accept=lambda value: value == 8)
        snapshot('04a-eight')
        assert_frame('04a-eight', eight)
        assert_paused()
        tap(r'\+10\s*s', 12)
        eighteen, _ = timeline(accept=lambda value: value == 18)
        snapshot('04b-eighteen')
        assert_frame('04b-eighteen', eighteen)
        assert_paused()
        tap(r'[−-]10\s*s', 12)
        eight_again, _ = timeline(accept=lambda value: value == 8)
        snapshot('04c-eight-again')
        assert_frame('04c-eight-again', eight_again)
        assert_paused()
        drag_start = eight_again
        tree = ui()
        backward_thumb = seek_thumb(tree)
    RESULT['paused_eight_to_eighteen_verified'] = True
    target_x = round(backward_thumb[0] + pixels_per_second*(duration*.75-drag_start))
    row = control(tree, r'\d+:\d\d\s*/\s*\d+:\d\d')
    assert row is not None and row[0][0] < backward_thumb[0] < target_x < row[0][2], 'Drag target outside movie timeline'
    trace('scrub', forward=forward, backward=backward, drag_start=drag_start,
          forward_thumb=forward_thumb, backward_thumb=backward_thumb,
          pixels_per_second=pixels_per_second, target_x=target_x,
          timeline_bounds=row[0])
    harness.adb('shell', 'input', 'swipe', str(backward_thumb[0]), str(backward_thumb[1]),
                str(target_x), str(backward_thumb[1]), '850')
    dragged, _ = timeline(accept=lambda value: 58 <= value <= 78)
    assert 58 <= dragged <= 78, dragged
    snapshot('05-drag')
    assert_frame('05-drag', dragged)
    assert_paused()
    RESULT.update(duration=duration, paused=before, forward=forward, backward=backward, scrub=dragged)
    server.shutdown()


if __name__ == '__main__':
    try:
        run()
    finally:
        with contextlib.suppress(Exception):
            snapshot('last-screen')
        with contextlib.suppress(Exception):
            logs = harness.adb('logcat', '-d', timeout=30, check=False)
            (PROOF / 'logcat.txt').write_bytes(logs)
            summary = surface_summary(logs.decode('utf-8', errors='replace'))
            (PROOF / 'surface-events.json').write_text(json.dumps(summary, indent=2))
            RESULT['codec_surface_generations'] = summary['codecs']
        print(json.dumps(RESULT, indent=2))
        (PROOF / 'seeks.json').write_text(json.dumps(RESULT, indent=2))
        (PROOF / 'media.json').write_text(json.dumps(STREAMS))

