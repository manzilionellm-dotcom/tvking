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

PROOF = pathlib.Path('proof')
ROOT = harness.ROOT
TITLE = 'QA seek movie'
STREAMS = []
RESULT = {}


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


def tap(label, timeout):
    if not harness.tap_label(label, timeout):
        raise RuntimeError(f'Cannot find control {label!r}')



def enter_movies(timeout=100):
    deadline = time.monotonic() + timeout
    movies = r'(?:^|\n)(?:Movies|Films)(?:\n|$)'
    while time.monotonic() < deadline:
        try:
            labels = harness.labels()
        except subprocess.TimeoutExpired:
            continue
        if any(re.search(movies, label, re.I) for label, _ in labels):
            tap(movies, 15)
            return
        if any(re.search(r'(?:^|\n)QA Live(?:\n|$)', label, re.I) for label, _ in labels):
            print('Checkpoint: imported fixture opened Live; returning to home', flush=True)
            harness.adb('shell', 'input', 'keyevent', 'KEYCODE_BACK')
            tap(movies, 100)
            return
        time.sleep(.3)
    raise RuntimeError('Neither home Movies nor imported QA Live was visible')

def snapshot(name):
    (PROOF / f'{name}.png').write_bytes(harness.adb('exec-out', 'screencap', '-p', timeout=45))
    (PROOF / f'{name}.xml').write_bytes(harness.adb('shell', 'cat', '/sdcard/qa.xml', check=False))


def timeline(timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            labels = harness.labels()
        except subprocess.TimeoutExpired:
            continue
        for label, _ in labels:
            match = re.search(r'(\d+:\d\d)\s*/\s*(\d+:\d\d)', label)
            if match:
                clock = lambda value: sum(int(p) * 60 ** i for i, p in enumerate(reversed(value.split(':'))))
                return clock(match[1]), clock(match[2])
    raise ValueError('Movie timeline unavailable')


def assert_frame(name, expected):
    frame = PROOF / f'{name}.png'
    deadline = time.monotonic() + 8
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


def run():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 18223), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    harness.adb('reverse', 'tcp:18223', 'tcp:18223')
    harness.build_clip()
    harness.start()
    assert harness.tap_label(r'(?:^|\n)(?:M3U|Xtream Codes)(?:\n|$)', 90), 'No free setup'
    RESULT['free_setup_opened'] = True
    print('Checkpoint: free setup opened', flush=True)
    snapshot('01-setup')
    harness.adb('shell', 'am', 'force-stop', harness.PKG)
    harness.preload(harness.VALID)
    harness.start()
    enter_movies()
    print('Checkpoint: movies opened', flush=True)
    if not harness.tap_label(r'(?:^|\n)QA seek movie(?:\n|$)', 6):
        tap('QA movies', 20)
        tap(TITLE, 30)
    tap(r'(?:^|\n)(?:Play|Lecture|Lire)(?:\n|$)', 25)
    # Wait for the decoder, then reveal the overlay if it has already faded.
    deadline = time.monotonic() + 60
    while not any(item.endswith('.ts') for item in STREAMS) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert any(item.endswith('.ts') for item in STREAMS), 'No movie media requested'
    if not harness.tap_label(r'(?:^|\n)Pause(?:\n|$)', 2):
        harness.adb('shell', 'input', 'tap', '460', '240')
        tap(r'(?:^|\n)Pause(?:\n|$)', 6)
    print('Checkpoint: movie paused', flush=True)
    before, duration = timeline()
    assert duration == 90, (before, duration)
    snapshot('02-paused')
    assert_frame('02-paused', before)
    tap(r'\+10\s*s', 12)
    forward, _ = timeline()
    assert forward == min(before + 10, duration), (before, forward)
    snapshot('03-forward')
    assert_frame('03-forward', forward)
    tap(r'[−-]10\s*s', 12)
    backward, _ = timeline()
    assert backward == before, (before, backward)
    snapshot('04-back')
    assert_frame('04-back', backward)
    # The Flutter Slider exposes Android's SeekBar accessibility role.
    tree = ET.fromstring(harness.adb('shell', 'cat', '/sdcard/qa.xml'))
    seekbar = next(node for node in tree.iter('node') if node.get('class') == 'android.widget.SeekBar')
    l, t, r, b = map(int, re.findall(r'\d+', seekbar.get('bounds')))
    harness.adb('shell','input','swipe',str(l+(r-l)//3),str((t+b)//2),str(l+3*(r-l)//4),str((t+b)//2),'850')
    dragged, _ = timeline()
    assert 58 <= dragged <= 78, dragged
    snapshot('05-drag')
    assert_frame('05-drag', dragged)
    RESULT.update(duration=duration, paused=before, forward=forward, backward=backward, scrub=dragged)
    server.shutdown()


if __name__ == '__main__':
    try:
        run()
    finally:
        with contextlib.suppress(Exception):
            snapshot('last-screen')
        with contextlib.suppress(Exception):
            (PROOF / 'logcat.txt').write_bytes(harness.adb('logcat', '-d', timeout=30, check=False))
        print(json.dumps(RESULT, indent=2))
        (PROOF / 'seeks.json').write_text(json.dumps(RESULT, indent=2))
        (PROOF / 'media.json').write_text(json.dumps(STREAMS))
