"""Preuves sur l'APK signé, expéditeur Android distinct et fournisseur local synthétique."""
import hashlib
import http.server
import json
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
from urllib.parse import parse_qs, urlsplit

PKG = 'com.sevenmotion.tv.seven_tv.lab.direct'
SENDER = 'test.zuno.sender/.Sender'
BASE = 'http://127.0.0.1:18793'
USER = 'Zq6userPrivate'
PASSWORD = 'Za9+passPrivate'
TOKEN = 'Qfixture/731+end='
QUERY = 'username=Zq6userPrivate&password=Za9%2BpassPrivate&token=Qfixture%2F731%2Bend%3D'
DIRECT = '/get.php?' + QUERY + '&type=m3u_plus&output=ts'
DENIED = '/refused.m3u?' + QUERY
FALLBACK = '/account/get.php?' + QUERY
NEW = '/ignored.m3u?' + QUERY
REPLACEMENT = '/replacement.m3u?' + QUERY
PLAIN = '/plain/get.php?username=Zq6userPrivate&password=Za9%2BpassPrivate&output=ts'
CHANNEL = 'Fixture Zuno Direct'
XT_CHANNEL = 'Fixture Zuno Secours'
FORM_MARKERS = ('paste your link or credentials', 'paste an address beginning',
                'paste text or a link', 'coller un lien ou des identifiants')
SECRETS = (USER.lower(), 'passprivate', 'qfixture', 'username=', 'password=', 'token=')

def adb(*args, timeout=25):
    return subprocess.check_output(['adb', *args], timeout=timeout).decode().strip()

def wait_for(test, message, seconds=40, delay=.4):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = test()
        if value:
            return value
        time.sleep(delay)
    raise AssertionError(message)

class Provider(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args):
        # Ni URLs ni identifiants dans le journal d'une tentative.
        pass

    def reply(self, status, mime, body, pause=False):
        # Attendre AVANT les en-têtes pour observer le véritable état de connexion.
        if pause:
            self.server.release.wait(45)
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        server = self.server
        server.requests.append(self.path)
        path = urlsplit(self.path)
        playlist = (f'#EXTM3U\n#EXTINF:-1 group-title="QA",{CHANNEL}\n'
                    f'{BASE}/stream.ts\n').encode()
        if self.path == DIRECT:
            self.reply(200, 'application/x-mpegURL', playlist, pause=True)
        elif self.path == REPLACEMENT:
            self.reply(200, 'application/x-mpegURL', playlist)
        elif self.path == DENIED:
            self.reply(403, 'text/plain', b'forbidden')
        elif self.path in (FALLBACK, PLAIN):
            self.reply(404, 'text/plain', b'no playlist')
        elif self.path == PLAIN + '&type=m3u_plus':
            self.reply(200, 'application/x-mpegURL', playlist)
        elif path.path == '/account/player_api.php':
            query = parse_qs(path.query)
            if query.get('username') != [USER] or query.get('password') != [PASSWORD]:
                self.reply(401, 'text/plain', b'denied')
                return
            action = query.get('action', [''])[0]
            data = {
                '': {'user_info': {'auth': 1, 'status': 'Active'}},
                'get_live_categories': [{'category_id': '1', 'category_name': 'QA'}],
                'get_live_streams': [{'stream_id': 37, 'name': XT_CHANNEL, 'category_id': '1'}],
            }.get(action, [])
            self.reply(200, 'application/json', json.dumps(data).encode())
        elif path.path == '/account/xmltv.php':
            self.reply(200, 'application/xml', b'<tv/>')
        else:
            self.reply(404, 'text/plain', b'not found')


def open_from_clipboard(text):
    sample = str(time.monotonic_ns())
    result = adb('shell', 'am', 'start', '-W', '-n', SENDER, '--es', 'sample', sample,
                 '--es', 'm3u', shlex.quote(text))
    if 'Error' in result:
        raise AssertionError("L'activité d'envoi n'a pas démarré")
    # N'ouvrir ZUNO que si la fenêtre distincte a effectivement copié ET relu le texte.
    wait_for(lambda: f'copied {sample}' in adb('logcat', '-d', '-s', 'ZunoQaSender:I'),
             'Le presse-papiers Android ne contient pas le nouveau texte')
    adb('shell', 'input', 'keyevent', 'KEYCODE_HOME')
    result = adb('shell', 'am', 'start', '-W', '-a', 'android.intent.action.MAIN',
                 '-c', 'android.intent.category.LAUNCHER', '-f', '0x10200000',
                 '-n', PKG + '/com.example.tv_king.MainActivity')
    if 'Error' in result:
        raise AssertionError("Le raccourci ZUNO ne démarre pas")


def launch(path):
    open_from_clipboard(BASE + path)


def fresh_install_state():
    # Ne concerne que l'identité LAB dédiée sur cet émulateur jetable.
    if adb('shell', 'pm', 'clear', PKG) != 'Success':
        raise AssertionError('Échec remise à zéro du LAB')


def foreground():
    activities = adb('shell', 'dumpsys', 'activity', 'activities')
    return any(PKG in line for line in activities.splitlines()
               if 'ResumedActivity' in line or 'topResumedActivity' in line)


def check_public_text(text):
    if any(secret in text.lower() for secret in SECRETS):
        raise AssertionError('Un identifiant privé apparaît dans la fenêtre ZUNO')


def read_screen(out, stage):
    labels = []
    has_editor = False
    try:
        adb('shell', 'uiautomator', 'dump', '/sdcard/zuno-window.xml', timeout=7)
        root = ET.fromstring(adb('shell', 'cat', '/sdcard/zuno-window.xml'))
        nodes = [n for n in root.iter('node') if n.get('package') == PKG]
        for n in nodes:
            labels.extend((n.get('text', ''), n.get('content-desc', '')))
        has_editor = any(n.get('class', '').endswith('EditText') for n in nodes)
    except (subprocess.SubprocessError, ET.ParseError):
        pass
    with tempfile.TemporaryDirectory() as tmp:
        frame = Path(tmp) / 'frame.png'
        with frame.open('wb') as output:
            subprocess.run(['adb', 'exec-out', 'screencap', '-p'], stdout=output,
                           timeout=8, check=True)
        # L'OCR couvre les surfaces Flutter qui ne publient pas leurs enfants
        # d'accessibilité sur cet AVD. Les couleurs seules ne prouvent pas un état.
        ocr = subprocess.run(['tesseract', str(frame), 'stdout', '--psm', '11'],
                             capture_output=True, timeout=10, check=True)
        words = ' '.join((' '.join(labels) + ' ' + ocr.stdout.decode(errors='replace')).lower().split())
        check_public_text(words)
        if has_editor or any(s in words for s in FORM_MARKERS):
            raise AssertionError('Le formulaire manuel est visible pendant ' + stage)
        if foreground():
            (out / f'auto-{stage}.png').write_bytes(frame.read_bytes())
            return words
    return ''


def visible(out, stage, predicate, seconds=45):
    def capture():
        if not foreground():
            return False
        words = read_screen(out, stage)
        return words and predicate(words)
    wait_for(capture, 'État de la fenêtre non confirmé : ' + stage, seconds)


def content_visible(words):
    # Le nom « ZUNO LAB Direct » sur le splash ne prouve pas l'arrivée au contenu.
    if 'fixture zuno' in words:
        return True
    return sum(bool(re.search(r'\b' + label + r'\b', words))
               for label in ('live', 'movies', 'series', 'guide', 'films', 'séries', 'direct')) >= 2


def rows():
    """Relire la base réelle et sa WAL avec adbd root; ne jamais imprimer les URL."""
    remote = f'/data/user/0/{PKG}/app_flutter/tv_king.db'
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / 'playlist.db'
        for suffix in ('', '-wal'):
            blob = subprocess.run(['adb', 'exec-out', 'cat', remote + suffix],
                                  capture_output=True, timeout=10).stdout
            if not suffix and not blob.startswith(b'SQLite format 3\x00'):
                return None
            if suffix and blob[:4] not in (bytes.fromhex('377f0682'), bytes.fromhex('377f0683')):
                continue
            Path(str(local) + suffix).write_bytes(blob)
        try:
            with sqlite3.connect(local) as conn:
                return conn.execute('SELECT p.type, p.channel_count, p.is_active, c.name '
                                    'FROM playlists p LEFT JOIN channels c ON c.playlist_id=p.id '
                                    'ORDER BY p.id, c.name').fetchall()
        except sqlite3.Error:
            return None


def catalogue(kind, channel):
    wait_for(lambda: rows() == [(kind, 1, 1, channel)],
             'Catalogue SQLite actif absent ou source dupliquée', seconds=50)


def verify(out, server):
    proof = {}
    def record(step, **checks):
        proof[step] = checks
        (out / 'auto-result.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2))
        print(step, json.dumps(checks, ensure_ascii=False), flush=True)

    fresh_install_state()
    launch(DIRECT)
    wait_for(lambda: DIRECT in server.requests, 'Requête M3U originale absente', seconds=100)
    try:
        visible(out, 'connexion', lambda text: 'connect' in text or 'connex' in text, seconds=20)
    finally:
        server.release.set()
    catalogue('m3u', CHANNEL)
    visible(out, 'charge', content_visible)
    assert server.requests.count(DIRECT) == 1, 'Téléchargement M3U dupliqué'
    assert not any('player_api.php' in path for path in server.requests), 'Secours sollicité malgré un M3U valide'
    record('premiere_ouverture', gestes=0, requetes_m3u=1, url_et_jeton_octets_identiques=True,
           chaine_active=CHANNEL, url_masquee=True)

    launch(NEW)
    wait_for(foreground, 'ZUNO ne revient pas au premier plan')
    time.sleep(5)
    catalogue('m3u', CHANNEL)
    assert server.requests.count(DIRECT) == 1 and not any('/ignored.m3u' in p for p in server.requests)
    record('source_existante', requetes_nouvelle_source=0, chaine_preservee=CHANNEL)

    fresh_install_state()
    request_count = len(server.requests)
    open_from_clipboard('Ordinary text from the test sender')
    visible(out, 'sans-lien', lambda s: 'copy your link' in s or 'copie ton lien' in s, seconds=90)
    assert len(server.requests) == request_count, 'Le texte ordinaire a provoqué une requête'
    record('sans_lien', gestes=0, consigne_neutre_visible=True, formulaire_visible=False,
           requetes=0)

    fresh_install_state()
    launch(DENIED)
    visible(out, 'refus', lambda s: ('retry' in s or 'try again' in s or 'réessayer' in s)
            and ('another method' in s or 'autre méthode' in s), seconds=100)
    assert DENIED in server.requests, 'URL refusée jamais présentée au serveur'
    assert rows() == [], 'Le refus a laissé une source ou une chaîne orpheline'
    record('refus', gestes=0, ecran_erreur=True, formulaire_visible=False, identifiants_visibles=False,
           lignes_orphelines=0)

    # Conserver les preuves des autres parcours si cette reprise échoue.
    warm_failure = None
    try:
        # Même profil et même processus après le refus : l'expéditeur remplace
        # son texte puis rend simplement le premier plan à ZUNO, sans action Retry.
        previous_pid = adb('shell', 'pidof', PKG)
        launch(REPLACEMENT)
        catalogue('m3u', CHANNEL)
        visible(out, 'remplacement', content_visible)
        assert server.requests.count(REPLACEMENT) == 1
        assert previous_pid and previous_pid == adb('shell', 'pidof', PKG)
        record('lien_corrige_apres_refus', gestes_dans_zuno=0, meme_processus=True,
               requetes_nouveau_lien=1, chaine_active=CHANNEL)

    except Exception as error:
        warm_failure = error
        try:
            read_screen(out, 'remplacement-echec')
        except Exception:
            pass
        db = rows()
        record('echec_lien_corrige', erreur=str(error), demandes_remplacement=server.requests.count(REPLACEMENT),
               pid_precedent=previous_pid, pid_courant=adb('shell','pidof',PKG),
               base_presente=db is not None, nombre_lignes=len(db) if db is not None else None,
               premier_plan=foreground())
        recent = adb('logcat', '-b', 'events', '-d', '-t', '400')
        events = [line for line in recent.splitlines() if PKG in line or 'test.zuno.sender' in line]
        safe = [line for line in events if not any(key in line.lower() for key in SECRETS)]
        (out / 'auto-activites.txt').write_text('\n'.join(safe))

    fresh_install_state()
    start_index = len(server.requests)
    launch(PLAIN)
    catalogue('m3u', CHANNEL)
    plain_calls = server.requests[start_index:]
    variant = PLAIN + '&type=m3u_plus'
    assert plain_calls[0] == PLAIN and plain_calls.count(variant) == 1
    assert not any('player_api.php' in path for path in plain_calls)
    record('export_m3u_compatible', gestes=0, url_fournie_en_premier=True,
           variante_m3u_plus_reussie_une_fois=True, chaine_active=CHANNEL)

    fresh_install_state()
    start_index = len(server.requests)
    launch(FALLBACK)
    catalogue('xtream', XT_CHANNEL)
    visible(out, 'secours', content_visible)
    calls = server.requests[start_index:]
    assert calls[0] == FALLBACK, 'La première tentative a changé le lien collé'
    actions = {parse_qs(urlsplit(p).query).get('action', [''])[0] for p in calls
               if urlsplit(p).path == '/account/player_api.php'}
    assert {'', 'get_live_streams', 'get_live_categories'} <= actions
    record('secours_xtream', gestes=0, m3u_refuse_avant_secours=True, auth_et_categories_et_chaines=True,
           chaine_active=XT_CHANNEL, meme_serveur_et_chemin=True)

    # Rejouer le partage seulement après les parcours sans intervention,
    # afin que la première ouverture précédente soit bien une installation vierge.
    from smoke import wait_gallery
    digest = hashlib.sha256((out / 'assets/Zuno-qa-recu.mp4').read_bytes()).hexdigest()
    adb('shell', 'am', 'start', '-W', '-n', SENDER)
    wait_gallery(digest, out)
    record('partage_video', galerie='Movies/ZUNO', sha256_octets_relus=digest)
    if warm_failure is not None:
        raise warm_failure


if __name__ == '__main__':
    directory = Path(sys.argv[1])
    with http.server.ThreadingHTTPServer(('127.0.0.1', 18793), Provider) as fixture:
        fixture.release = threading.Event()
        fixture.requests = []
        threading.Thread(target=fixture.serve_forever, daemon=True).start()
        adb('reverse', 'tcp:18793', 'tcp:18793')
        try:
            verify(directory, fixture)
        finally:
            fixture.release.set()
            fixture.shutdown()
