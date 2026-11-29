"""Contrôle d'un APK installé, d'un expéditeur distinct et de MediaStore."""
import csv
import hashlib
import http.server
import re
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

PKG = 'com.sevenmotion.tv.seven_tv.lab.imports'
SENDER = 'test.zuno.sender/.Sender'
PLAYLIST_PATH = '/get.php?username=qa&password=p%2Bs&type=m3u_plus&output=ts&token=Q%2F007'
CLIPBOARD_URL = 'https://127.0.0.1:18793' + PLAYLIST_PATH
out = Path(sys.argv[1])
events = []

def adb(*args, timeout=20):
    return subprocess.check_output(['adb', *args], timeout=timeout).decode().strip()

class Fixture(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args):
        # Les vérifications ci-dessous ne publient pas de paramètres d'URL.
        pass

    def do_GET(self):
        events.append(self.path)
        if self.path != PLAYLIST_PATH:
            self.send_error(404)
            return
        data = b'#EXTM3U\n#EXTINF:-1 group-title="QA",Fixture Zuno\nhttp://127.0.0.1:18793/stream.ts\n'
        self.send_response(200)
        self.send_header('Content-Type','application/x-mpegURL')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

def share():
    adb('shell', 'am', 'start', '-W', '-n', SENDER)

def wait_gallery(expected):
    end = time.monotonic() + 45
    uri = 'content://media/external/video/media'
    diagnostics = set()
    while time.monotonic() < end:
        listing = adb('shell', 'content', 'query', '--uri', uri, '--projection',
                      '_id:_display_name:_size:relative_path:is_pending')
        for line in listing.splitlines():
            if 'relative_path=Movies/ZUNO/' not in line or 'is_pending=0' not in line:
                continue
            mid = re.search(r'_id=(\d+)', line)
            name = re.search(r'_display_name=([^,]+)', line)
            if not mid or not name or not re.fullmatch(r'[\w. ()-]+', name[1]):
                continue
            diagnostics.add(line)
            for path in ('/sdcard/Movies/ZUNO/', '/data/media/0/Movies/ZUNO/'):
                with tempfile.TemporaryDirectory() as tmp:
                    local = Path(tmp) / 'video.mp4'
                    pull = subprocess.run(['adb', 'pull', path + name[1], str(local)],
                                          capture_output=True, timeout=10)
                    if pull.returncode == 0 and local.is_file():
                        data = local.read_bytes()
                        digest = hashlib.sha256(data).hexdigest()
                        diagnostics.add(f'{path} : {len(data)} octets, {digest}')
                        if digest == expected:
                            (out / 'galerie.txt').write_text('\n'.join(sorted(diagnostics)))
                            print('MediaStore public + copie relue par adb pull :',
                                  name[1], len(data), digest, flush=True)
                            return
                    else:
                        diagnostics.add(path + ' : ' + pull.stderr.decode(errors='replace').strip()[:240])
            # La commande content emploie parfois une sortie texte en cas de refus.
            # Garder stdout binaire, stderr à part, et diagnostiquer ce cas.
            read = subprocess.run(['adb', 'shell', '-T', 'content', 'read', '--uri',
                                   uri + '/' + mid[1]], capture_output=True, timeout=10)
            digest = hashlib.sha256(read.stdout).hexdigest()
            diagnostics.add(f'URI : code {read.returncode}, {len(read.stdout)} octets, '
                            f'{digest}, préfixe {read.stdout[:12].hex()}')
            if digest == expected:
                (out / 'galerie.txt').write_text('\n'.join(sorted(diagnostics)))
                print('MediaStore public et contenu extrait : SHA-256', digest, flush=True)
                return
        time.sleep(.6)
    message = f'SHA-256 attendu {expected}\n{listing}\n' + '\n'.join(sorted(diagnostics))
    (out / 'galerie.txt').write_text(message)
    raise AssertionError(message)


def screen_pixels():
    path = out / 'accueil.png'
    with path.open('wb') as f:
        subprocess.run(['adb', 'exec-out', 'screencap', '-p'], stdout=f, check=True, timeout=8)
    return path


def optical_button():
    # Secours quand le pont d'accessibilité de l'émulateur ne livre qu'une
    # SurfaceView. Le texte unique de détection ET son bouton sont obligatoires.
    capture = screen_pixels()
    result = subprocess.run(['tesseract', str(capture), 'stdout', '--psm', '11', 'tsv'],
                            capture_output=True, timeout=12)
    words = []
    for row in csv.DictReader(result.stdout.decode(errors='replace').splitlines(), delimiter='\t'):
        label = row.get('text', '').lower().strip(' .·|:!?')
        if label:
            x,y,w,h = (int(row[k]) for k in ('left','top','width','height'))
            words.append((label, x, y, x+w, y+h))
    (out / 'ecran-texte.txt').write_text(' '.join(word[0] for word in words))
    for tag in words:
        if tag[0] not in ('m3u', 'm3u-link'):
            continue
        line_height = max(10, tag[4] - tag[2])
        same_row = [w for w in words if abs(w[2] - tag[2]) < 2.3 * line_height]
        if not any(w[0] in ('clipboard', 'detected', 'détecté', 'found', 'presse-papiers')
                   for w in same_row):
            continue
        for w in same_row:
            if w[0] in ('paste', 'coller'):
                return w[1:]
    return None

def screen():
    try:
        adb('shell', 'uiautomator', 'dump', '/sdcard/import.xml', timeout=12)
        xml = adb('shell', 'cat', '/sdcard/import.xml')
        root = ET.fromstring(xml)
    except (subprocess.SubprocessError, ET.ParseError):
        return None
    (out / 'screen.xml').write_text(xml)
    return root


def label(node):
    return (node.get('content-desc', '') + ' ' + node.get('text', '')).strip().lower()


def rectangle(node):
    match = re.fullmatch(r'\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]', node.get('bounds', ''))
    return tuple(map(int, match.groups())) if match else None


def banner_button(root):
    # Le formulaire possède depuis la 119 un autre bouton « Coller ». Seul
    # celui sur la même ligne que la détection valide la nouvelle fonction.
    nodes = [n for n in root.iter('node') if n.get('package') == PKG]
    markers = [rectangle(n) for n in nodes if 'm3u link found' in label(n)
               or 'm3u détecté' in label(n)]
    buttons = [rectangle(n) for n in nodes if label(n) in ('paste', 'coller')]
    for marker in markers:
        if not marker:
            continue
        candidates = [b for b in buttons if b and
                      min(marker[3], b[3]) > max(marker[1], b[1])]
        if candidates:
            return min(candidates, key=lambda b: abs(b[1] + b[3] - marker[1] - marker[3]))
    return None


def has_imported_channel():
    # Si le lecteur occupe déjà toute la surface, son nom peut être masqué.
    # Le repli lit la liste effectivement active et sa chaîne dans SQLite.
    remote = f'/data/user/0/{PKG}/app_flutter/tv_king.db'
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'tv_king.db'
        for suffix in ('', '-wal'):
            blob = subprocess.run(['adb', 'exec-out', 'cat', remote + suffix],
                                  capture_output=True, timeout=10)
            # Sur certaines versions adb, exec-out ne remonte pas le code
            # d'échec de cat. Un diagnostic texte n'est pas un fichier SQLite.
            if suffix:
                if blob.stdout[:4] not in (bytes.fromhex('377f0682'), bytes.fromhex('377f0683')):
                    continue
            elif not blob.stdout.startswith(b'SQLite format 3\x00'):
                return False
            Path(str(path) + suffix).write_bytes(blob.stdout)
        try:
            with sqlite3.connect(path) as conn:
                rows = conn.execute("""
                    SELECT p.channel_count, c.stream_url FROM channels c
                    JOIN playlists p ON p.id = c.playlist_id
                    WHERE p.is_active = 1 AND c.name = ? AND p.type = 'm3u'
                """, ('Fixture Zuno',)).fetchall()
        except sqlite3.Error:
            # Un commit WAL peut coïncider avec la lecture de deux fichiers.
            return False
        return rows == [(1, 'http://127.0.0.1:18793/stream.ts')]


def confirm_import():
    end = time.monotonic() + 45
    while PLAYLIST_PATH not in events and time.monotonic() < end:
        time.sleep(.25)
    assert PLAYLIST_PATH in events, 'URL HTTP absente ou paramètres modifiés'
    assert not any(urlparse(p).path == '/player_api.php' for p in events), 'Appel Xtream inattendu'
    print('Un appui sur le bandeau a lancé la requête HTTP.', flush=True)
    # Le marquage affiché peut être le guide, la liste ou le titre du lecteur.
    for _ in range(2):
        root = screen()
        if root is not None and any('fixture zuno' in label(n) for n in root.iter('node')
                                    if n.get('package') == PKG):
            print('Import confirmé par la chaîne Fixture Zuno affichée.', flush=True)
            return
    # Image de test google_apis sans Play Store. Aucun changement du binaire
    # installé : adb root ne concerne que le démon de cet émulateur jetable.
    adb('root')
    adb('wait-for-device')
    if adb('shell', 'id', '-u') != '0':
        raise AssertionError('Chaîne non affichée et base de test inaccessible')
    while time.monotonic() < end:
        if has_imported_channel():
            print('Import confirmé dans SQLite : une liste active, une chaîne Fixture Zuno.', flush=True)
            return
        time.sleep(.5)
    raise AssertionError('Requête HTTP reçue mais import dans ZUNO non confirmé')


def paste():
    adb('shell', 'am', 'start', '-W', '-n', SENDER, '--es', 'm3u',
        shlex.quote(CLIPBOARD_URL))
    deadline = time.monotonic() + 100
    last_ocr = 0
    while time.monotonic() < deadline:
        root = screen()
        bounds = banner_button(root) if root is not None else None
        if not bounds and time.monotonic() - last_ocr > 4:
            last_ocr = time.monotonic()
            bounds = optical_button()
        if bounds:
            assert not events, 'Connexion avant validation'
            screen_pixels()
            x1, y1, x2, y2 = bounds
            adb('shell', 'input', 'tap', str((x1 + x2) // 2), str((y1 + y2) // 2))
            confirm_import()
            assert events.count(PLAYLIST_PATH) == 1, 'Nombre de téléchargements M3U inattendu'
            assert not any(urlparse(p).path == '/player_api.php' for p in events), 'Appel Xtream inattendu'
            return
        time.sleep(.5)
    raise AssertionError('Bandeau presse-papiers et son bouton Coller introuvables')

def main():
    server=http.server.ThreadingHTTPServer(('127.0.0.1',18793),Fixture)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    adb('reverse','tcp:18793','tcp:18793')
    errors = []
    try:
        share()
        expected = hashlib.sha256((out / 'assets/Zuno-qa-recu.mp4').read_bytes()).hexdigest()
        wait_gallery(expected)
    except Exception as error:
        print('Échec du témoin galerie :', error, flush=True)
        errors.append(f'Galerie : {error}')
    try:
        adb('shell', 'am', 'force-stop', PKG)
        paste()
    except Exception as error:
        print('Échec du témoin M3U :', error, flush=True)
        errors.append(f'M3U : {error}')
        screen_pixels()
    finally:
        server.shutdown()
    if errors:
        raise AssertionError('\n'.join(errors))


if __name__ == '__main__':
    main()
