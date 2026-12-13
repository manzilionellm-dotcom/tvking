#!/usr/bin/env python3
"""Banc NovaTube sur émulateur TV isolé. Aucune adresse de production.

La vidéo échantillonnée garde les intervalles réels. Le banc mesure séparément
l'accusé Atlas, la liste actionnable, l'image en mouvement et la stabilité.
Les touches ADB ne représentent jamais une mesure télécommande → dalle.
"""
import contextlib
import csv
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
import os
from pathlib import Path
import re
import statistics
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import threading
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw, ImageFont
from channel_failure_benchmark import PORT, PLAYLIST, read_marker
from regional_live_source import encode

PKG = 'com.sevenmotion.novatube.tv'
CLOCK = time.monotonic
OK = 'KEYCODE_DPAD_CENTER'
DOWN, UP = 'KEYCODE_CHANNEL_DOWN', 'KEYCODE_CHANNEL_UP'


def elapsed(start):
    return round(CLOCK() - start, 3)


def adb(*args, binary=False, timeout=12, check=True):
    p = subprocess.run(['adb', '-s', os.environ['ANDROID_SERIAL'], *args],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       check=check, timeout=timeout)
    return p.stdout if binary else p.stdout.decode(errors='replace').strip()


def shell(*args, **kwargs):
    return adb('shell', *args, **kwargs)


def key(*keys):
    shell('input', 'keyevent', *keys)


capture_lock = threading.Lock()

def capture():
    # Deux appels concurrents à screencap engorgent le compositeur logiciel.
    with capture_lock:
        return capture_one()


def capture_one():
    # PNG sur l'émulateur coûte du temps et biaise la mesure. Chaque capture
    # brute Android 36 comporte un en-tête puis les pixels RGBA du compositeur.
    raw = adb('exec-out', 'screencap', binary=True, timeout=6)
    if len(raw) >= 16:
        w, h, fmt = struct.unpack('<III', raw[:12])
        header = len(raw) - 4*w*h
        if fmt in (1, 2) and header in (12, 16) and w and h:
            return Image.frombytes('RGB', (w, h), raw[header:], 'raw', 'RGBX')
    with Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p', binary=True))) as im:
        return im.convert('RGB')


def labels(ocr, save=None):
    # Ne sortir ni l'arbre brut ni le texte OCR. Seulement les mots des mires
    # et des menus servent à décider si la grille est affichée.
    try:
        if ocr:
            shot = capture()
            if save:
                shot.save(save)
            # Les deux mires de la grille sont en haut de la colonne centrale.
            # Un recadrage limite la charge OCR et exclut le bandeau de reprise.
            if looks_like_grid(shot):
                return 'grid'
            buf = io.BytesIO()
            shot.save(buf, format='PNG', compress_level=1)
            raw = subprocess.check_output(['tesseract', 'stdin', 'stdout', '--psm', '11', 'tsv'],
                                          input=buf.getvalue(), stderr=subprocess.DEVNULL, timeout=6)
            return [(' '.join(re.findall('[a-z]+', (r['text'] or '').lower())),
                     (int(r['left'])+int(r['width'])/2)/shot.width,
                     (int(r['top'])+int(r['height'])/2)/shot.height)
                    for r in csv.DictReader(io.StringIO(raw.decode(errors='replace')), delimiter='\t')]
        path = '/data/local/tmp/novatube-lab.xml'
        shell('rm', '-f', path)
        shell('uiautomator', 'dump', path, timeout=7)
        data = ET.fromstring(adb('exec-out', 'cat', path, binary=True))
        w, h = map(int, re.findall(r'(\d+)x(\d+)', shell('wm', 'size'))[-1])
        result = []
        for n in data.iter('node'):
            if n.get('package') != PKG or n.get('enabled') != 'true':
                continue
            bounds = [int(x) for x in re.findall(r'\d+', n.get('bounds', ''))]
            if len(bounds) != 4:
                continue
            a, b, c, d = bounds
            if a >= c or b >= d:
                continue
            text = ' '.join((n.get('content-desc',''), n.get('text','')))
            result.append((' '.join(re.findall('[a-z]+', text.lower())), (a+c)/(2*w), (b+d)/(2*h)))
        return result
    except (ValueError, OSError, IndexError, ET.ParseError, subprocess.SubprocessError):
        return []


def looks_like_grid(shot):
    # La présence des DEUX libellés, sur deux lignes différentes, est exigée.
    w, h = shot.size
    part = shot.crop((int(w*.34),0,int(w*.59),int(h*.29)))
    buf = io.BytesIO()
    part.resize((part.width*2,part.height*2)).save(buf, format='PNG')
    txt = subprocess.check_output(['tesseract','stdin','stdout','--psm','6'],
        input=buf.getvalue(),stderr=subprocess.DEVNULL,timeout=5).decode(errors='replace').lower()
    lines = txt.splitlines()
    return any('alpha' in a and 'bravo' in b for a,b in zip(lines,lines[1:])) or len([a for a in lines if 'mire' in a]) >= 2


def screen(rows):
    words = {word for label, _, _ in rows for word in label.split()}
    names = [(label.split(), y) for label,x,y in rows if .18 < x < .70]
    hit = [y for parts,y in names if {'mire', 'alpha', 'bravo'}.intersection(parts)]
    home = bool({'movies', 'films', 'series', 'tonight'}.intersection(words) and
                {'live', 'direct', 'favorites', 'favourites', 'favoris'}.intersection(words))
    if len(hit) >= 2 and max(hit)-min(hit) > .027 and not home:
        return 'grid'
    if home:
        return 'home'
    return 'unknown'


class Movie:
    """Captures du vrai parcours, masquage du code local, aucune image simulée."""
    def __init__(self, path, version):
        self.path, self.version = path, version
        self.stop = threading.Event()
        self.stage, self.hide = 'Accueil', True
        self.frames = []
        self.folder = tempfile.TemporaryDirectory()
        self.thread = threading.Thread(target=self.sample, daemon=True)
        self.thread.start()

    def sample(self):
        fontpath = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
        font = ImageFont.truetype(fontpath, 18) if Path(fontpath).is_file() else ImageFont.load_default()
        zero = CLOCK()
        while not self.stop.is_set():
            stage, hide = self.stage, self.hide
            try:
                im = capture().resize((960, 540))
                stamp = elapsed(zero)
                frame = Image.new('RGB', (960, 582), '#0B1626')
                frame.paste(im)
                draw = ImageDraw.Draw(frame)
                if hide:
                    draw.rectangle((0, 248, 959, 539), fill='#0B1626')
                    draw.text((26, 292), 'Identifiant local masque', font=font, fill='white')
                draw.text((18, 551), f'TV 36 emulee   /   {self.version}   /   {stamp:.1f} s   /   {stage}',
                          font=font, fill='white')
                name = f'{len(self.frames):06}.jpg'
                frame.save(Path(self.folder.name) / name, quality=87)
                self.frames.append((stamp, name))
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            self.stop.wait(.19)

    def finish(self):
        self.stop.set()
        self.thread.join(timeout=18)
        if self.thread.is_alive() or len(self.frames) < 2:
            return {'state': 'unavailable'}
        rows = []
        for i, (stamp, name) in enumerate(self.frames):
            duration = self.frames[i+1][0]-stamp if i+1 < len(self.frames) else .5
            rows.extend([f"file '{name}'", f'duration {duration:.3f}'])
        rows.append(f"file '{self.frames[-1][1]}'")
        directory = Path(self.folder.name)
        (directory/'frames.txt').write_text('\n'.join(rows)+'\n')
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-f','concat','-safe','1',
                        '-i','frames.txt','-vf','fps=20,format=yuv420p','-an','-c:v','libx264',
                        '-threads','2','-preset','veryfast','-crf','20','-movflags','+faststart',
                        str(self.path.resolve())], cwd=directory, check=True, timeout=150)
        self.folder.cleanup()
        return {'state':'sampled_adb', 'captures':len(self.frames), 'audio':False,
                'max_gap_s':round(max(b[0]-a[0] for a,b in zip(self.frames,self.frames[1:])),3),
                'duration_s': self.frames[-1][0]-self.frames[0][0]}


@contextlib.contextmanager
def streams():
    # Deux flux HLS synthétiques de même profil. Le compteur, l'identifiant de
    # chaîne et la parité sont incrustés dans chaque image avant l'encodage.
    evidence = {'A': [], 'B': [], 'list': []}

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def log_request(self, code='-', size='-'):
            if code == 200 and self.path.startswith('/channels.m3u'):
                evidence['list'].append(CLOCK())
            if code == 200 and self.path.endswith('.ts') and self.path[:3] in ('/A/', '/B/'):
                evidence[self.path[1]].append(CLOCK())

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        http = ThreadingHTTPServer(('127.0.0.1', PORT), functools.partial(Handler, directory=tmp))
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        workers = []
        try:
            lines = ['#EXTM3U']
            for ch, title in [('A','Mire Alpha'),('B','Mire Bravo')]:
                (folder/ch).mkdir()
                workers.append(encode(ch, folder/ch))
                lines += [f'#EXTINF:-1 tvg-id="lab.{ch}",{title}', f'http://127.0.0.1:{PORT}/{ch}/index.m3u8']
            (folder/'channels.m3u').write_text('\n'.join(lines)+'\n')
            deadline = CLOCK()+90
            while any(len(list((folder/c).glob('*.ts'))) < 3 for c in 'AB'):
                if CLOCK() > deadline or any(p.poll() is not None for p in workers):
                    raise RuntimeError('fixture_not_ready')
                time.sleep(.25)
            thread.start()
            yield evidence
        finally:
            if thread.is_alive():
                http.shutdown()
            http.server_close()
            for proc in workers:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def movement(start, target, timeout=22):
    previous = None
    samples = []
    first = confirmed = None
    while CLOCK()-start < timeout:
        try:
            channel, frame = read_marker(capture())
        except (ValueError, OSError, subprocess.SubprocessError):
            channel = frame = None
        t = elapsed(start)
        samples.append([t, channel, frame])
        if channel != target:
            previous = None
            continue
        if previous is not None and 0 < (frame-previous[1]) % (1 << 20) < (1 << 19):
            first, confirmed = previous[0], t
            break
        if previous is None or frame != previous[1]:
            previous = (t, frame)
    return {'target':target, 'first_confirmed_frame_s':first, 'motion_s':confirmed, 'samples':samples}


def summarize(trials, metric='motion_s'):
    # Échecs classés après les observations. Pas de p95 si le rang est inconnu.
    values = sorted(t[metric] for t in trials if t.get(metric) is not None)
    rank = math.ceil(.95*len(trials))
    return {'attempts':len(trials), 'confirmed':len(values), 'failures':len(trials)-len(values),
            'median_success_s':statistics.median(values) if values else None,
            'p95_s':values[rank-1] if 0 < rank <= len(values) else None}


def provision(report, movie):
    cfg = json.loads((Path(os.environ['RUNNER_TEMP'])/'atlas.json').read_text())
    base = cfg['url'].rstrip('/')
    if base not in ('http://127.0.0.1:8788', 'http://localhost:8788'):
        raise RuntimeError('local_panel_required')
    headers = {'Content-Type':'application/json'}

    def api(method, route, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = Request('http://127.0.0.1:8788'+route, method=method, headers=headers, data=data)
        with urlopen(req, timeout=8) as response:
            return json.load(response)

    token = api('POST','/api/v1/auth/login',{'email':'admin','password':cfg['adminSecret']})['token']
    headers['Authorization'] = 'Bearer '+token
    deadline = CLOCK()+70
    while True:
        devices = api('GET','/api/v1/devices')['items']
        if len(devices) == 1:
            break
        if devices or CLOCK() > deadline:
            raise RuntimeError('expected_one_local_device')
        time.sleep(.4)
    route = '/api/v1/sources/'+quote(devices[0]['mac'],safe='')
    # L'activation n'est pas l'affectation de la liste. En cas de refus
    # sur le panel local, l'essai de la liste reste possible séparément.
    movie.stage = 'Activation sur Atlas local'
    activation = CLOCK()
    headers['Idempotency-Key'] = f'novatube-tv-lab-{time.time_ns()}'
    try:
        req = Request('http://127.0.0.1:8788/api/v1/activate', method='POST', headers=headers,
                      data=json.dumps({'mac':devices[0]['mac'],'plan':'yearly',
                                       'app_id':'app_novatube4k'}).encode())
        with urlopen(req, timeout=8) as response:
            report['activation_http'] = response.status
    except HTTPError as err:
        report['activation_http'] = err.code
    except OSError:
        report['activation_http'] = None
    finally:
        del headers['Idempotency-Key']
    report['activation_request_s'] = elapsed(activation)
    movie.stage = 'Validation sur Atlas local'
    submitted = CLOCK()
    info = api('PUT',route,{'sources':[{'type':'m3u','label':'Laboratoire TV','m3u_url':PLAYLIST}]})
    origin = CLOCK()
    report['publication_request_s'] = round(origin-submitted,3)
    rev = info['rev']
    if not isinstance(rev,int) or rev < 1:
        raise RuntimeError('invalid_revision')
    report.update(revision=rev, ack_s=None, grid_s=None, usable_s=None, restart=False)
    movie.stage = 'Liste validee sur Atlas local'
    done = threading.Event()

    def poll():
        while not done.is_set():
            try:
                revisions = api('GET',route+'/revisions')['revisions']
                if any(row.get('rev') == rev and row.get('state') == 'acknowledged' for row in revisions):
                    report['ack_s'] = elapsed(origin)
                    break
            except (OSError, ValueError, KeyError):
                pass
            done.wait(.35)

    threading.Thread(target=poll, daemon=True).start()
    return origin, done


def navigate(start, result, limit, movie=None):
    # Aucun redémarrage ici. Si l'accueil apparaît, ouvrir « Direct ».
    # La carte « Reprendre » peut prendre le focus après la première lecture.
    # L'aperçu peut déjà demander A. Il n'est jamais compté comme plein écran.
    step = 0
    entered = None
    while CLOCK()-start < limit:
        snap = None
        if not movie and not (Path(sys.argv[1])/'first-cold-finished').exists() and step in (1,3,6,9,13,16):
            snap = Path(sys.argv[1])/f'cold-{step}.png'
        if step and not movie:
            time.sleep(.5)
        rows = labels(step%12 != 11,snap)
        state = 'grid' if rows == 'grid' else screen(rows)
        step += 1
        if state == 'grid':
            result['grid_s'] = elapsed(start)
            if movie:
                movie.hide = False
                movie.stage = 'Liste de chaines visible'
                time.sleep(.7)
            return True
        if state == 'home' and (entered is None or CLOCK()-entered > 15):
            result.setdefault('home_s', elapsed(start))
            if movie:
                movie.hide = False
                movie.stage = 'Ouverture de Direct'
            # Le repère « Direct » évite de lancer le carrousel à la place du
            # catalogue. L'ouverture de la chaîne reste pilotée par D-pad OK.
            direct = next(((x,y) for text,x,y in rows if text in ('live','direct') and x < .28 and y < .48), None)
            if direct:
                size = re.findall(r'(\d+)x(\d+)', shell('wm','size'))[-1]
                pos = [str(round(a*int(b))) for a,b in zip(direct,size)]
                result['home_action'] = 'tap_live'
                entered = CLOCK()
                shell('input','tap',*pos)
            elif entered is None and step >= 3:
                result['home_action'] = 'dpad_ok'
                entered = CLOCK()
                key(OK)
    return False


def start_activity(component):
    start = CLOCK()
    shell('am','start','-a','android.intent.action.MAIN','-c',
          'android.intent.category.LEANBACK_LAUNCHER','-n',component)
    return start


def open_first(report, start, evidence, movie=None):
    report['media_before_ok'] = bool(evidence['A'] and evidence['A'][-1] >= start)
    action = CLOCK()
    if movie:
        movie.stage = 'OK sur Mire Alpha'
    key(OK)
    report.update(movement(action,'A'))
    if report['motion_s'] is not None:
        report['process_to_motion_s'] = round(action-start+report['motion_s'],3)
        report['usable_s'] = report['grid_s']


def change(target):
    origin = CLOCK()
    key(DOWN if target == 'B' else UP)
    return movement(origin, target)


def cold(component, evidence):
    shell('am','force-stop', PKG,timeout=35)
    if shell('pidof',PKG,check=False):
        return {'error':'process_present'}
    # L'ancienne surface peut rester en mémoire après la fin du processus.
    time.sleep(1.5)
    start = start_activity(component)
    result = {}
    time.sleep(4)
    if navigate(start,result,85):
        time.sleep(1.7)
        open_first(result,start,evidence)
    else:
        result['error'] = 'grid_unconfirmed'
    folder = Path(sys.argv[1])
    if not result.get('motion_s') and not (folder/'cold-failed.png').exists():
        try:
            capture().save(folder/'cold-failed.png')
        except (ValueError,OSError,subprocess.SubprocessError):
            pass
    # Ne pas déclencher le mode de sécurité des redémarrages rapprochés.
    time.sleep(max(0, 12-(CLOCK()-start)))
    return result


def wake():
    key('KEYCODE_SLEEP')
    time.sleep(3)
    slept = bool(re.search(r'mWakefulness=(Asleep|Dozing)|Display Power: state=OFF', shell('dumpsys','power')))
    start = CLOCK()
    key('KEYCODE_WAKEUP')
    shell('wm','dismiss-keyguard',check=False)
    return {'sleep_observed':slept, **movement(start,'A',30)}


def outage(evidence):
    # Retirer exclusivement les routes de ce banc. Les deux encodeurs restent
    # en marche. Reprise validée seulement après un nouveau segment livré.
    ports = (PORT,8788)
    try:
        for port in ports:
            adb('reverse','--remove',f'tcp:{port}')
        routes = adb('reverse','--list')
        cut = CLOCK()
        time.sleep(18)
        tail = [t for t in evidence['A'] if t > cut+2]
    finally:
        for port in ports:
            adb('reverse',f'tcp:{port}',f'tcp:{port}')
    restored = CLOCK()
    while CLOCK()-restored < 45:
        if evidence['A'] and evidence['A'][-1] >= restored:
            break
        time.sleep(.15)
    fresh = bool(evidence['A'] and evidence['A'][-1] >= restored)
    return {'routes_absent':all(f'tcp:{p}' not in routes for p in ports),
            'cut_s':elapsed(cut) - elapsed(restored), 'segments_while_cut':len(tail),
            'new_segment':fresh, **(movement(restored,'A',60) if fresh else {'motion_s':None})}


def stability(duration, output, evidence):
    started = CLOCK()
    previous = None
    failures = wrong = faults = samples = 0
    with (output/'stability.jsonl').open('w', buffering=1) as log:
        for n in range(math.ceil(duration/3)+1):
            time.sleep(max(0, started+min(n*3,duration)-CLOCK()))
            try:
                channel, frame = read_marker(capture())
            except (ValueError, OSError, subprocess.SubprocessError):
                channel = frame = None
            t = elapsed(started)
            samples += 1
            if channel is None:
                failures += 1
            elif channel != 'A':
                wrong += 1
            elif previous is not None and previous == frame:
                faults += 1
            previous = frame if channel == 'A' else None
            log.write(json.dumps([t,channel,frame,len(evidence['A'])])+'\n')
    return {'elapsed_s': elapsed(started), 'interval_s':3,'samples':samples,'unreadable':failures,
            'wrong_channel':wrong,'repeated_frame':faults}


def execute(output, report, evidence, snapshot):
    if not os.environ['ANDROID_SERIAL'].startswith('emulator-'):
        raise RuntimeError('expected_disposable_emulator')
    api = shell('getprop','ro.build.version.sdk')
    if api != '36' or 'feature:android.software.leanback' not in shell('pm','list','features'):
        raise RuntimeError('expected_tv_36')
    package = shell('dumpsys','package',PKG)
    version = re.search(r'versionName=([^\s]+)',package)[1]
    code = int(re.search(r'versionCode=(\d+)',package)[1])
    path = shell('pm','path',PKG).splitlines()
    if len(path)!=1 or not path[0].startswith('package:'):
        raise RuntimeError('wrong_apk')
    component = shell('cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN',
                      '-c','android.intent.category.LEANBACK_LAUNCHER',PKG).splitlines()[-1]
    if not component.startswith(PKG+'/'):
        raise RuntimeError('wrong_component')
    report.update(api=api, version=version, code=code, package=PKG,
                  sha256=shell('sha256sum',path[0].split(':',1)[1]).split()[0])
    panel = report['panel'] = {}
    # Une machine dédiée par série. Aucun encodage vidéo durant les mesures.
    series = os.environ.get('LAB_SERIES','all')
    report.update(series=series, screen=shell('wm','size'),density=shell('wm','density'))
    movie = Movie(output/'parcours.mp4',version) if series=='all' else SimpleNamespace()
    done = None
    try:
        start_activity(component)
        if series != "all":
            time.sleep(10)
        origin, done = provision(panel,movie)
        if navigate(origin,panel,95,movie):
            open_first(panel,origin,evidence,movie)
            if series=='all' and panel.get('motion_s') is not None:
                movie.stage='Mire Alpha en mouvement'
                time.sleep(1.5)
                movie.stage='Zapping vers Mire Bravo'
                report['demo_zap'] = change('B')
                time.sleep(2)
        else:
            panel['error']='grid_unconfirmed_no_restart'
        if evidence['list']:
            panel['list_request_s'] = round(evidence['list'][0]-origin,3)
    finally:
        if done:
            done.set()
        try:
            report['video'] = movie.finish() if series=='all' else {'state':'independent'}
        except (OSError,subprocess.SubprocessError) as err:
            report['video'] = {'error':type(err).__name__}
        snapshot('panel')
    # Les essais suivants sont indépendants du parcours filmé et de son coût.
    if series=='endurance':
        if panel.get('motion_s') is None and cold(component,evidence).get('motion_s') is None:
            raise RuntimeError('no_stability_baseline')
        report['stability'] = stability(int(os.environ['LAB_STABILITY_SECONDS']),output,evidence)
        report['state']='complete'
        return
    trials = report['cold'] = []
    count = int(os.environ.get('LAB_COLD_COUNT','20'))
    for _ in range(0 if series=='zap' else count):
        try:
            trial = cold(component,evidence)
        except subprocess.TimeoutExpired:
            trial = {'error':'adb_timeout'}
            time.sleep(3)
        except subprocess.CalledProcessError:
            trial = {'error':'adb_command_failed'}
            time.sleep(3)
        trials.append(trial)
        (output/'first-cold-finished').touch()
        report['cold_summary'] = summarize(trials)
        report['cold_first_frame_summary'] = summarize(trials,'first_confirmed_frame_s')
        report['process_summary'] = summarize(trials,'process_to_motion_s')
        snapshot('cold')
    if series=='cold':
        report['state']='complete'
        return
    if (trials[-1] if trials else panel).get('motion_s') is None:
        if cold(component,evidence).get('motion_s') is None:
            raise RuntimeError('no_zap_baseline')
    zaps = report['zaps'] = []
    for n in range(20):
        zaps.append(change('B' if n%2==0 else 'A'))
        report['zap_summary'] = summarize(zaps)
        report['zap_first_frame_summary'] = summarize(zaps,'first_confirmed_frame_s')
        snapshot('zap')
        time.sleep(1)
        if zaps[-1]['motion_s'] is None:
            # La touche suivante exige une chaîne de départ connue.
            if cold(component,evidence).get('motion_s') is None:
                raise RuntimeError('zap_target_unconfirmed')
            if n%2 == 0 and change('B')['motion_s'] is None:
                raise RuntimeError('cannot_restore_B')
    burst = CLOCK()
    key(DOWN,UP,DOWN)
    report['burst'] = movement(burst,'B')
    if report['burst']['motion_s'] is not None:
        time.sleep(1)
        report['burst']['settled'] = movement(CLOCK(),'B',4)['motion_s'] is not None
        change('A')
    if movement(CLOCK(),'A',6)['motion_s'] is None and cold(component,evidence).get('motion_s') is None:
        raise RuntimeError('burst_recovery_failed')
    snapshot('burst')
    for name in ('wake','reconnect'):
        trials = report[name] = []
        for _ in range(10):
            try:
                trial = wake() if name=='wake' else outage(evidence)
            except (subprocess.SubprocessError, OSError):
                trial = {'error':'adb_failure', 'motion_s':None}
            trials.append(trial)
            snapshot(name)
            if trial.get('motion_s') is None and cold(component,evidence).get('motion_s') is None:
                raise RuntimeError('recovery_failed')
    report['state']='complete'


def main():
    output = Path(sys.argv[1])
    output.mkdir(parents=True,exist_ok=True)
    report = {'state':'incomplete','device':'Android TV emulator','stream':'local HLS 1080p25 AVC + AAC',
              'timing':'ADB dispatch to sampled fullscreen counter, seconds, upper bound. Preview may be playing. No speaker audio captured.'}

    def snapshot(stage):
        if stage in ('panel','end') or (stage == 'cold' and len(report['cold']) == 1):
            try:
                # Ne conserver que les causes de sortie et le nombre d'erreurs,
                # jamais les journaux bruts, les clés d'installation ou les MAC.
                reasons = shell('dumpsys','activity','exit-info',PKG,check=False)
                crash = adb('logcat','-d','-b','crash','-v','brief',check=False)
                mem = shell('dumpsys','meminfo',PKG,check=False)
                gfx = shell('dumpsys','gfxinfo',PKG,check=False)
                cpu = shell('dumpsys','cpuinfo',check=False)
                report.setdefault('system',{})[stage] = {
                    'pss_kb':re.findall(r'TOTAL PSS:\s*(\d+)',mem),
                    'cpu_pct':re.findall(r'([\d.]+)% \d+/'+re.escape(PKG)+':',cpu),
                    'frames':re.findall(r'(?:Total frames rendered|Janky frames): (\d+)',gfx)}
                report.setdefault('diagnostics',{})[stage] = {
                    'active':bool(shell('pidof',PKG,check=False)),
                    'exits':re.findall(r'reason=(\d+ *\([A-Z_ ]+\))',reasons)[:6],
                    'crash_mentions':crash.count(PKG)}
            except (OSError,subprocess.SubprocessError):
                pass
        # La CI lit le bilan en parallèle, sans jamais voir de JSON incomplet.
        temp = output/'lab.tmp'
        temp.write_text(json.dumps(report,indent=2)+'\n')
        temp.replace(output/'lab.json')
        print(json.dumps({k:v for k,v in report.items() if k.endswith('_summary')}|
                         {'stage':stage, 'grid_s':report.get('panel',{}).get('grid_s')}),flush=True)

    try:
        with streams() as evidence:
            execute(output,report,evidence,snapshot)
    except Exception as err:
        report['error']=str(err) if type(err) is RuntimeError else type(err).__name__
        raise SystemExit(report['error']) from None
    finally:
        snapshot('end')


if __name__ == '__main__':
    main()
