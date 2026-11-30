"""Operate only on a freshly created, rooted AOSP AVD. Use synthetic data and local media."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from xml.etree import ElementTree as ET

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image

PKG = 'com.sevenmotion.tv.seven_tv'
ROOT = '/data/user/0/' + PKG
DB = ROOT + '/app_flutter/tv_king.db'
PREFS = ROOT + '/shared_prefs/FlutterSharedPreferences.xml'
RECORDING = '/sdcard/Android/data/' + PKG + '/files/Recordings/zuno-controlled-proof.ts'
BASE = 'http://127.0.0.1:18223/'
CHANNEL = 'm3u-82001-0'
NAME = 'Zuno visual proof'
KEY_NAME = 'flutter.security.playlist_key_v1'
START = 'flutter.tv.startup.open_last_channel'
PW = 'non-secret-test-value'
TABLES = {
    'playlists': ('name,type,m3u_url,xtream_server,xtream_username,xtream_password', 'id in (82001,82002)'),
    'channels': ('external_id,name,category,stream_url', 'playlist_id=82001'),
    'favorites_by_profile': ('profile_id,channel_id', "channel_id='m3u-82001-0'"),
    'recently_watched_by_profile': ('profile_id,channel_id', "channel_id='m3u-82001-0'"),
    'recordings': ('channel_id,channel_name,file_path,file_size_bytes', 'id=82001'),
}

def adb(*args, **kwargs):
    return subprocess.run(['adb', *args], check=True, stdout=subprocess.PIPE,
                          timeout=35, **kwargs).stdout

def shell(cmd):
    return adb('shell', cmd).decode().strip()

def exists(path):
    return shell("if test -f '%s'; then echo yes; fi" % path) == 'yes'

def write(path, data):
    adb('shell', f"cat > '{path}'", input=data)

def snapshot(conn):
    return {table: conn.execute(f'SELECT {columns} FROM {table} WHERE {where} ORDER BY 1,2').fetchall()
            for table, (columns, where) in TABLES.items()}

def dump_bytes(path):
    return adb('exec-out', 'cat', path)

def prefs_tree():
    return ET.fromstring(dump_bytes(PREFS))

def existing_identity_preferences(tree):
    # Attest only values naturally created on the disposable prior installation.
    # Do not seed or grant an activation. No ID, secret, or licence value is logged.
    stable_names = ('device.virtual_mac.v1', 'device.secret.v1', 'subscription.first_launch_ms',
                    'subscription.paid_until_ms', 'subscription.trial_until_ms', 'subscription.block')
    result = {}
    for name in stable_names:
        element = tree.find(f"*[@name='flutter.{name}']")
        if element is not None:
            value = element.text if element.text is not None else element.get('value', '')
            result[name] = hashlib.sha256(value.encode()).hexdigest()
    return result

def db_copy(local):
    if not exists(DB):
        raise RuntimeError('The previous APK did not create its tv_king.db. No fixture can claim that origin.')
    for suffix in ('', '-wal', '-shm'):
        if exists(DB + suffix):
            (local / ('capture.db' + suffix)).write_bytes(dump_bytes(DB + suffix))
    # SQLite replays any committed WAL frames in the local copy while the app is stopped.
    with sqlite3.connect(local / 'capture.db') as source, sqlite3.connect(local / 'standalone.db') as out:
        source.backup(out)
    return sqlite3.connect(local / 'standalone.db')

def seed(local):
    if not exists(PREFS):
        raise RuntimeError('Previous APK has not initialized Flutter shared preferences.')
    tree = prefs_tree()
    key_node = tree.find(f"*[@name='{KEY_NAME}']")
    if key_node is None:
        key_node = ET.SubElement(tree, 'string', name=KEY_NAME)
        key_node.text = base64.urlsafe_b64encode(os.urandom(32)).decode()
    key = base64.urlsafe_b64decode(key_node.text)
    start_node = tree.find(f"*[@name='{START}']")
    if start_node is None:
        start_node = ET.SubElement(tree, 'boolean', name=START)
    startup_value = 'false' if os.environ.get('LAB_VARIANT') == 'manual' else 'true'
    start_node.set('value', startup_value)
    if os.environ.get('LAB_VARIANT') == 'software':
        pixel_engine = 'flutter.zuno.player.image.engine.v1'
        choice = tree.find(f"*[@name='{pixel_engine}']")
        if choice is None: choice = ET.SubElement(tree, 'string', name=pixel_engine)
        choice.text = 'software'
    write(PREFS, ET.tostring(tree, encoding='utf-8', xml_declaration=True))
    nonce = os.urandom(12)
    encrypted = 'enc1:' + base64.urlsafe_b64encode(nonce + AESGCM(key).encrypt(nonce, PW.encode(), None)).decode()
    ts = Path('fixture/segment-00.ts').read_bytes()
    shell(f"mkdir -p '{RECORDING.rsplit('/', 1)[0]}'")
    write(RECORDING, ts)
    now = int(time.time() * 1000)
    conn = db_copy(local)
    with conn:
        conn.execute("""INSERT INTO playlists(id,name,type,m3u_url,created_at,is_active,channel_count)
                        VALUES(82001, 'Zuno lab M3U', 'm3u', ?, ?, 1, 1)""", (BASE + 'list.m3u', now))
        conn.execute("""INSERT INTO playlists(id,name,type,xtream_server,xtream_username,xtream_password,created_at)
                        VALUES(82002, 'Zuno lab Xtream', 'xtream', 'https://example.invalid', 'lab', ?, ?)""",
                     (encrypted, now))
        conn.execute("""INSERT INTO channels(playlist_id,external_id,name,category,stream_url)
                        VALUES(82001, ?, ?, 'QA', ?)""", (CHANNEL, NAME, BASE + 'stream.m3u8'))
        conn.execute('INSERT INTO favorites_by_profile(profile_id,channel_id) VALUES (?,?)', ('p1', CHANNEL))
        conn.execute('INSERT INTO recently_watched_by_profile(profile_id,channel_id,last_watched_at) VALUES (?,?,?)',
                     ('p1', CHANNEL, now))
        conn.execute("""INSERT INTO recordings(id,channel_id,channel_name,file_path,started_at,ended_at,file_size_bytes)
                        VALUES(82001,?,?,?,?,?,?)""", (CHANNEL, NAME, RECORDING, now - 2000, now, len(ts)))
    expected = snapshot(conn)
    conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    conn.close()
    # These are copies from this test's disconnected emulator. The checkpointed database contains
    # the pre-existing rows and all newly committed fixtures. Preserve the Android file ownership.
    for suffix in ('-wal', '-shm'):
        if exists(DB + suffix):
            write(DB + suffix, b'')
    write(DB, (local / 'standalone.db').read_bytes())
    Path('expected.json').write_text(json.dumps({
        'rows': expected, 'recording_digest': hashlib.sha256(ts).hexdigest(),
        'prior_identity': existing_identity_preferences(tree)
    }))
    print('Seeded through the previous APK database schema: 2 sources, encrypted synthetic password, channel, favorite, recent channel and recording.')

def verify(local):
    expected = json.loads(Path('expected.json').read_text())
    conn = db_copy(local)
    rows = json.loads(json.dumps(snapshot(conn)))
    if rows != expected['rows']:
        raise RuntimeError('Seeded business records changed during replacement or launch.')
    assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    assert not conn.execute('PRAGMA foreign_key_check').fetchall()
    prefs = prefs_tree()
    assert prefs.find(f"*[@name='{START}']").get('value') == ('false' if os.environ.get('LAB_VARIANT') == 'manual' else 'true')
    stable_preferences = existing_identity_preferences(prefs)
    for name, digest in expected.get('prior_identity', {}).items():
        if stable_preferences.get(name) != digest:
            raise RuntimeError('Prior device or licence preference changed: ' + name)
    print('Prior-generated device or licence preferences verified (keys only):',
          ', '.join(sorted(expected.get('prior_identity', {}))) or '(none created by prior APK)')
    key = base64.urlsafe_b64decode(prefs.find(f"*[@name='{KEY_NAME}']").text)
    encrypted = next(row[-1] for row in rows['playlists'] if row[1] == 'xtream')
    blob = base64.urlsafe_b64decode(encrypted.removeprefix('enc1:'))
    assert AESGCM(key).decrypt(blob[:12], blob[12:], None).decode() == PW
    assert hashlib.sha256(dump_bytes(RECORDING)).hexdigest() == expected['recording_digest']
    print('Verified after APK launch: playlist rows, authenticated synthetic Xtream secret, channel/category, favorite/profile, history, startup setting and recorded MPEG-TS bytes. SQLite integrity and foreign keys pass.')

def observe_video():
    colors = []
    max_primary = {'red': 0, 'blue': 0}
    last_palette = []
    deadline = time.monotonic() + 50
    for i in range(55):
        if time.monotonic() >= deadline:
            break
        if i % 6 == 0 and len(colors) < 2:
            with tempfile.TemporaryDirectory():
                try:
                    shell('uiautomator dump /sdcard/zuno-probe.xml >/dev/null')
                    xml = ET.fromstring(dump_bytes('/sdcard/zuno-probe.xml'))
                    actions = []
                    for node in xml.iter('node'):
                        rid = node.get('resource-id', '')
                        label = (node.get('text', '') + ' ' + node.get('content-desc', '')).strip().casefold()
                        priority = None
                        if rid.endswith('permission_deny_button') or label in ('got it', 'ok', 'later', 'skip', 'not now', 'close'):
                            priority = 0
                        elif 'zuno visual proof' in label:
                            priority = 1
                        elif label in ('live tv', 'live', 'direct', 'tv en direct', 'watch live', 'chaînes en direct'):
                            priority = 2
                        if priority is None:
                            continue
                        pts = [int(n) for n in re.findall(r'\d+', node.get('bounds', ''))]
                        if len(pts) == 4:
                            actions.append((priority, pts))
                    if actions and not colors:
                        priority, pts = min(actions, key=lambda item: item[0])
                        shell(f'input tap {(pts[0]+pts[2])//2} {(pts[1]+pts[3])//2}')
                        print(f'UI action on fixture (permission=0, channel=1, live=2): {priority}')
                except (ValueError, subprocess.SubprocessError, ET.ParseError):
                    pass
        img = Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p'))).convert('RGB').resize((48,48))
        pixels = list(img.getdata())
        last_palette = sorted(img.getcolors(48*48), reverse=True)[:5]
        for name, channel, other in [('red',0,2),('blue',2,0)]:
            count = sum(p[channel] > 130 and p[channel] - max(p[1],p[other]) > 110 for p in pixels)
            max_primary[name] = max(max_primary[name], count)
            # A full screen or letterboxed pane must change between the fixture's two colors.
            if count > len(pixels) * .15 and (not colors or colors[-1] != name):
                colors.append(name)
        media_log = Path('fixture-server.txt').read_text()
        fetched = re.findall(r'GET /segment-(\d+)\.ts .*?" 200', media_log)
        if len(set(fetched)) >= 2 and len(colors) >= 2:
            assert PKG in shell('dumpsys activity activities | grep -E "topResumedActivity|mResumedActivity|ResumedActivity:"')
            print('Synthetic local HLS playback observed in target UI: alternating colors', ','.join(colors),
                  'and distinct served TS segments:', len(set(fetched)))
            return
        time.sleep(.5)
    media_log = Path('fixture-server.txt').read_text()
    fetches = sorted(set(re.findall(r'GET /(segment-\d+\.ts|stream\.m3u8|list\.m3u) ', media_log)))
    print('Controlled origin requests:', fetches)
    print('Peak red/blue pixel counts out of 2304:', max_primary, 'last RGB modes:', last_palette)
    surface_list = shell('dumpsys SurfaceFlinger --list').splitlines()
    for surface in (name for name in surface_list if 'SurfaceView' in name and PKG in name):
        safe_name = surface.replace("'", "")
        samples = shell(f"dumpsys SurfaceFlinger --latency '{safe_name}'").splitlines()
        advanced = [line.split()[1] for line in samples[1:] if len(line.split()) == 3 and line.split()[1] not in ('0','9223372036854775807')]
        print('SurfaceView present timestamps:', len(set(advanced)))
    diagnostics = shell('dumpsys media.metrics')
    fields = re.findall(r'(?:frames[-.]rendered|frames[-.]released|frames[-.]dropped|frames[-.]decoded|codec[-.]name|mime)[=:]\s*(?:[\w.-]+|video/avc)', diagnostics, re.I)
    print('Media codec diagnostic fields:', sorted(set(fields))[:80])
    blackbox = ROOT + '/files/blackbox.log'
    if exists(blackbox):
        lines = dump_bytes(blackbox).decode(errors='replace').splitlines()
        player_notes = [re.sub(r'https?://\S+|(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', '[redacted]', line)
                        for line in lines if re.search(r'\[(?:IMAGE|SON|PLAYER|SCREEN|DIRECT|LECTEUR|ZAP)\]',line)]
        print('ZUNO fixture playback notes:', player_notes[-30:])
    proc= shell(f'pidof {PKG}')
    if re.fullmatch(r'\d+',proc):
        player_log = adb('logcat','-d','--pid='+proc,'-s','CCodec','MediaCodec','ACodec','ExoPlayerImplInternal','MediaCodecVideoRenderer','MediaCodecRenderer','Codec2Client','SurfaceUtils','flutter').decode(errors='replace')
        interesting = [line for line in player_log.splitlines() if re.search(r'video/avc|avc\.decoder|codec error|fallback|Decoder failed|Playback error|SurfaceFactory|first.?frame|join|EGL_BAD|unknown sample',line,re.I)]
        print('ZUNO controlled fixture codec log:', [re.sub(r'https?://\S+','[redacted]',line)[:320] for line in interesting[-32:]])
    video_metrics = [line for line in diagnostics.splitlines() if 'video/avc' in line.lower() or 'avc.decoder' in line.lower()]
    for row in video_metrics[-6:]:
        names = re.findall(r'(?:[A-Za-z.-]*(?:frames|decoder|codec|mime)[A-Za-z.-]*)[=:][^, ;}]+',row, re.I)
        print('H.264 codec entries:', names[:30])
    print('Foreground:', shell('dumpsys activity activities | grep -E "topResumedActivity|mResumedActivity|ResumedActivity:"')[:500])
    # This device contains only lab fixtures. Strip address, identifier and URL values from UI diagnostics.
    if exists('/sdcard/zuno-probe.xml'):
        xml = ET.fromstring(dump_bytes('/sdcard/zuno-probe.xml'))
        labels = [n.get('text') or n.get('content-desc') or n.get('resource-id') for n in xml.iter('node')]
        labels = [re.sub(r'https?://\S+|[0-9a-fA-F:-]{10,}|[\w.+-]+@[\w.-]+', '[redacted]', t).replace('\n', ' ')[:90] for t in labels if t]
        print('Last fixture UI labels:', labels[:35])
    raise RuntimeError(f'Local HLS render not established; observed color transitions={colors}.')

if __name__ == '__main__':
    assert os.environ['ANDROID_SERIAL'] == 'emulator-5554'
    assert shell('getprop ro.kernel.qemu') == '1'
    assert shell('id -u') == '0'
    mode = sys.argv[1]
    with tempfile.TemporaryDirectory() as tmp:
        if mode == 'seed':
            seed(Path(tmp))
        elif mode == 'verify':
            verify(Path(tmp))
        elif mode == 'observe-video':
            observe_video()
        else:
            raise ValueError(mode)
