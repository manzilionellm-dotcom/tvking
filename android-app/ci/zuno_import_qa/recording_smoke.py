"""De la touche REC du lecteur signé à l'entrée vidéo publique du même appareil."""
import csv
import hashlib
import json
import re
import shlex
import sqlite3
import tempfile
import subprocess
import threading
import time
from pathlib import Path

from PIL import Image

import smoke

out = smoke.out
PKG = smoke.PKG
timeline = []
served = []


def mark(event, **data):
    entry = dict(event=event, elapsed=round(time.monotonic() - started, 2), **data)
    timeline.append(entry)
    (out / 'rec.json').write_text(json.dumps(timeline, indent=2))
    print(entry, flush=True)


class LiveSource(smoke.Fixture):
    def do_GET(self):
        if self.path != '/stream.ts':
            return super().do_GET()
        self.send_response(200)
        self.send_header('Content-Type', 'video/mp2t')
        self.end_headers()
        request = {'bytes': 0}
        served.append(request)
        # Une horloge audio/vidéo continue par connexion, du H.264 avec une
        # image clé chaque seconde, PAT/PMT répétés, débit voisin du direct.
        process = subprocess.Popen([
            'ffmpeg','-nostdin','-v','error','-re','-stream_loop','-1',
            '-i', str(out / 'fixture-live.mp4'),'-map','0:v:0','-map','0:a:0',
            '-c','copy','-bsf:v','h264_mp4toannexb','-muxrate','700k',
            '-mpegts_flags','+resend_headers','-f','mpegts','pipe:1'],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            while block := process.stdout.read(188 * 28):
                self.wfile.write(block)
                request['bytes'] += len(block)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            process.kill()
            process.wait()
            process.stdout.close()


def key(code):
    smoke.adb('shell','input','keyevent',code)


def trace():
    result = subprocess.run(['adb','shell','cat',f'/data/user/0/{PKG}/files/blackbox.log'],
                            capture_output=True, text=True, timeout=10)
    return result.stdout


def frame(name):
    path = out / (name + '.png')
    with path.open('wb') as dest:
        subprocess.run(['adb','exec-out','screencap','-p'], stdout=dest, check=True, timeout=12)
    return path


def tap(bounds):
    x1,y1,x2,y2 = bounds
    smoke.adb('shell','input','tap',str((x1+x2)//2),str((y1+y2)//2))


def find_label(needle, root):
    if root is not None:
        nodes = [n for n in root.iter('node') if n.get('package') == PKG and
                 needle in re.split(r'[\s,.;:/]+', smoke.label(n))]
        nodes.sort(key=lambda n: (n.get('clickable') != 'true', len(smoke.label(n))))
        for node in nodes:
            if bounds := smoke.rectangle(node):
                return bounds
    capture = frame('navigation')
    ocr = subprocess.run(['tesseract', str(capture), 'stdout', '--psm','11','tsv'],
                         capture_output=True, text=True, timeout=12)
    for r in csv.DictReader(ocr.stdout.splitlines(), delimiter='\t'):
        if r.get('text','').strip(' .:,|').lower() == needle:
            x,y,w,h = [int(r[k]) for k in ('left','top','width','height')]
            return x,y,x+w,y+h
    return None


def open_player():
    end = time.monotonic() + 100
    attempts = 0
    while time.monotonic() < end:
        log = trace()
        if 'Lecteur ouvert' in log:
            mark('plein_ecran', ouverture_journal=True)
            return
        direct = 'Direct ouvert' in log
        root = smoke.screen()
        bounds = find_label('fixture' if direct else 'live', root)
        if 'Lecteur ouvert' in trace():
            mark('plein_ecran', ouverture_journal=True)
            return
        if direct and attempts % 3 == 0:
            # Le Direct pose le focus initial sur la première chaîne.
            key('KEYCODE_DPAD_CENTER')
        elif bounds:
            tap(bounds)
        elif direct:
            key('KEYCODE_DPAD_RIGHT')
            key('KEYCODE_DPAD_CENTER')
        else:
            key('KEYCODE_DPAD_LEFT')
            key('KEYCODE_DPAD_CENTER')
        attempts += 1
        time.sleep(2)
    raise AssertionError('Ouverture effective du lecteur plein écran non confirmée')


def observe_picture():
    # testsrc2 peint les deux côtés de la dalle ; l'aperçu du guide est
    # confiné à droite. Deux acquisitions indépendantes vérifient le mouvement.
    previous = None
    end = time.monotonic() + 30
    while time.monotonic() < end:
        with Image.open(frame('lecture')) as image:
            pixels = list(image.convert('RGB').resize((96,54)).getdata())
        vivid = [max(p)-min(p)>85 and max(p)>112 for p in pixels]
        left = sum(v for i,v in enumerate(vivid) if i%96 < 40)/(40*54)
        right = sum(v for i,v in enumerate(vivid) if i%96 >= 56)/(40*54)
        changes = 0 if previous is None else sum(
            max(abs(a-b) for a,b in zip(p,q))>22 for p,q in zip(pixels,previous))/len(pixels)
        if min(left,right) > .25 and changes > .003:
            mark('image_animee', gauche=round(left,3), droite=round(right,3), mouvement=round(changes,3))
            return
        previous = pixels
        time.sleep(1)
    mark('image_non_qualifiee', requetes_video=len(served))


def files():
    folder = f'/sdcard/Android/data/{PKG}/files/Recordings'
    result = subprocess.run(['adb','shell','find',folder,'-type','f','-name',"'*.ts'"],
                            text=True, capture_output=True, timeout=8)
    return {line.strip() for line in result.stdout.splitlines() if line.startswith(folder+'/')}


def size(path):
    v = smoke.adb('shell','stat -c %s ' + shlex.quote(path))
    return int(v) if v.isdigit() else 0


def media():
    text = smoke.adb('shell','content','query','--uri','content://media/external/video/media',
                     '--projection','_id:_display_name:mime_type:relative_path:is_pending:_size')
    (out / 'mediastore.txt').write_text(text)
    rows = {}
    for line in text.splitlines():
        id_ = re.search(r'_id=(\d+)',line)
        name = re.search(r'_display_name=([^,]+)',line)
        if id_ and name and 'relative_path=Movies/ZUNO/' in line and 'is_pending=0' in line:
            rows[id_[1]] = (name[1],line)
    return rows


def recording_row(filename):
    remote = f'/data/user/0/{PKG}/app_flutter/tv_king.db'
    try:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'local.db'
            for suffix in ('', '-wal'):
                blob = subprocess.run(['adb','exec-out','cat',remote+suffix],
                                      capture_output=True, timeout=10).stdout
                if suffix and blob[:4] not in (bytes.fromhex('377f0682'),bytes.fromhex('377f0683')):
                    continue
                if not suffix and not blob.startswith(b'SQLite format 3\0'):
                    return []
                Path(str(db)+suffix).write_bytes(blob)
            with sqlite3.connect(db) as conn:
                return conn.execute(
                    'SELECT channel_name, started_at, ended_at, file_size_bytes, device_copy_status '
                    'FROM recordings WHERE substr(file_path,-?)=?',
                    (len(filename),filename)).fetchall()
    except sqlite3.Error:
        return []


def export_rec():
    initial = files()
    before = set(media())
    mark('avant_rec', videos_galerie=len(before))
    key('KEYCODE_R')
    end = time.monotonic() + 45
    created = None
    fallback = False
    while time.monotonic() < end:
        new = files() - initial
        if len(new) == 1 and size(next(iter(new))) > 0:
            created = new.pop()
            break
        # Android peut distribuer R à l'IME. Ne retenter la touche média
        # que si aucun fichier n'a été créé par le premier geste.
        if not fallback and not new and time.monotonic() > end - 28:
            key('KEYCODE_MEDIA_RECORD')
            fallback = True
        time.sleep(.7)
    if not created:
        raise AssertionError('Aucun nouveau TS privé après la commande REC')
    first = size(created)
    mark('premiers_octets', octets=first)
    time.sleep(9)
    last = size(created)
    assert last > first + 188*100, 'Le fichier TS ne croît pas'
    mark('croissance_ts', octets=last)
    key('KEYCODE_R' if not fallback else 'KEYCODE_MEDIA_RECORD')
    expect_prefix = Path(created).stem
    end = time.monotonic() + 110
    while time.monotonic() < end:
        for id_,(name,row) in media().items():
            if id_ in before or not name.endswith('.mp4') or 'mime_type=video/mp4' not in row:
                continue
            if not re.fullmatch(r'[\w. ()-]+', name):
                continue
            if not name.lower().startswith(expect_prefix.lower()) and 'fixture' not in name.lower():
                continue
            verify_mp4(name,id_,row,created)
            return
        time.sleep(1)
    mark('statut_app_apres_arret', lignes=recording_row(Path(created).name))
    raise AssertionError('Nouvelle ligne MediaStore MP4 publiée introuvable après arrêt REC')


def verify_mp4(name,id_,row,created):
    path = out / 'rec-public.mp4'
    rel = f'/sdcard/Movies/ZUNO/{name}'
    subprocess.run(['adb','pull', rel, str(path)],check=True,capture_output=True,timeout=35)
    result = json.loads(subprocess.check_output([
        'ffprobe','-v','error','-count_frames','-show_entries',
        'format=format_name,duration,size:stream=codec_type,codec_name,width,height,nb_read_frames,duration',
        '-of','json',str(path)],timeout=25))
    (out/'ffprobe.json').write_text(json.dumps(result,indent=2))
    tracks = result['streams']
    assert any(s['codec_name']=='h264' and int(s.get('nb_read_frames',0))>=30 for s in tracks), tracks
    assert any(s['codec_name']=='aac' and int(s.get('nb_read_frames',0))>=80 for s in tracks), tracks
    assert float(result['format']['duration'])>2 and 'mp4' in result['format']['format_name'], result
    subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(path),'-map','0:v:0',
                    '-map','0:a:0','-f','null','-'],check=True,timeout=35)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert int(re.search(r'_size=(\d+)',row)[1]) == path.stat().st_size
    private_size = size(created)
    mark('mp4_rec_decode', media_id=id_, nom=name, sha256=digest, octets=path.stat().st_size,
         duree=result['format']['duration'], ts_conserve=private_size)
    end = time.monotonic()+18
    while time.monotonic() < end:
        rows = recording_row(Path(created).name)
        if len(rows)==1:
            channel, start, stop, recorded, state = rows[0]
            if channel=='Fixture Zuno' and stop and stop>start and recorded==private_size and state=='saved':
                mark('fiche_rec_confirmee', etat=state, octets=recorded)
                return
        time.sleep(.6)
    raise AssertionError(f'Fiche REC privée non confirmée : {rows}')


started = time.monotonic()
server = smoke.http.server.ThreadingHTTPServer(('127.0.0.1',18793), LiveSource)
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    smoke.adb('reverse','tcp:18793','tcp:18793')
    smoke.paste()
    open_player()
    observe_picture()
    export_rec()
finally:
    frame('fin-rec')
    (out/'journal-app.txt').write_text('\n'.join(line for line in trace().splitlines()
        if re.search(r'\[(SCREEN|REC|VIDEO|PLAYER|IMAGE)\]',line))[-30000:])
    (out/'source.json').write_text(json.dumps(served))
    server.shutdown()
