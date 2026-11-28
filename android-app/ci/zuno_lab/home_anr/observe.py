"""Triage d'un retour HOME sur l'AVD sans source. Le ZIP Android ne quitte pas le runner."""
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from unittest.mock import patch

PKG = 'com.sevenmotion.tv.seven_tv.lab'
KIT = Path(__file__).resolve().parents[1]
EVENTS = ('am_proc_start', 'am_proc_died', 'am_anr', 'am_kill')


def adb(*args, timeout=20):
    # Les sorties libres d'Android peuvent contenir d'autres processus.
    # Les conserver en mémoire seulement jusqu'à l'extraction des champs admis.
    try:
        result = subprocess.run(['adb', *args], capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return result.stdout.decode('utf-8', 'replace') if result.returncode == 0 else ''


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')


def scrub(value):
    value = re.sub(r'(?i)https?://\S+|(?:[a-f0-9]{2}:){5}[a-f0-9]{2}|[\w.+-]+@[\w.-]+\.[a-z]+', '[expurgé]', value)
    value = re.sub(r'(?i)(?:username|password|token|authorization)[=:]\s*\S+', '[expurgé]', value)
    return re.sub(r'/data/(?:app|user)/[^\s()]*', '[chemin privé]', value)


def exit_records(raw):
    records = []
    for part in re.split(r'(?=ApplicationExitInfo\s*(?:#|\())', raw):
        proc = re.search(r'\bprocess=([^\s,}]+)', part)
        pid = re.search(r'\bpid=(\d+)', part)
        why = re.search(r'\breason=(\d+)\s*\(([^)]*)\)', part)
        stamp = re.search(r'\btimestamp=([\d-]+[ T][\d:.]+)', part)
        if not (proc and pid and why and stamp and proc[1] == PKG):
            continue
        desc = re.search(r'\bdescription=([^\n]*?)(?:\s+state=|\s+trace=|\n|$)', part)
        records.append({'pid': int(pid[1]), 'device_time': stamp[1], 'reason_code': int(why[1]),
                        'reason': why[2], 'description': scrub(desc[1].strip()) if desc else None})
    return records


def package_events(raw):
    out = []
    for line in raw.splitlines():
        match = re.match(r'\s*(\d+\.\d+)\s+.*?\b(am_proc_start|am_anr|am_kill|am_proc_died)\s*:\s*\[(.*)\]\s*$', line)
        if not match:
            continue
        kind = match[2]
        fields = match[3].split(',', 5 if kind == 'am_proc_start' else 4)
        pos = 3 if kind == 'am_proc_start' else 2
        if len(fields) <= pos or fields[pos].strip() != PKG or not fields[1].strip().isdigit():
            continue
        entry = {'device_epoch_s': float(match[1]), 'tag': kind, 'pid': int(fields[1])}
        if kind == 'am_anr' and len(fields) == 5:
            entry['reason'] = scrub(fields[4].strip())
        out.append(entry)
    return out


def last_anr(raw, ids):
    who = re.search(r'(?m)^\s*ANR in\s+([^\s(]+)', raw)
    pid = re.search(r'(?m)^\s*PID:\s*(\d+)', raw)
    if not who or who[1] != PKG or not pid or int(pid[1]) not in ids:
        return None
    reason = re.search(r'(?m)^\s*Reason:\s*(.+)$', raw)
    return {'pid': int(pid[1]), 'reason': scrub(reason[1]) if reason else None}


def process_stacks(raw, ids):
    sections = []
    for part in re.split(r'(?m)(?=^----- pid \d+ at )', raw):
        head = re.match(r'^----- pid (\d+) at (.*?) -----', part)
        if not head or int(head[1]) not in ids:
            continue
        if not re.search(r'(?m)^Cmd line:\s*' + re.escape(PKG) + r'\s*$', part):
            continue
        threads = {}
        for thread in re.split(r'(?m)(?=^")', part):
            tag = re.match(r'^"([^"]+)"', thread)
            if not tag or not re.search(r'(^main$|\.ui$|\.raster$|\.platform$|RenderThread|FlutterEngine)', tag[1]):
                continue
            frames = []
            for line in thread.splitlines()[1:]:
                if not line.strip() or line.startswith('-----'):
                    break
                if re.match(r'\s*(?:at |native:|#\d+|\| |[-] (?:waiting|locked|sleeping|parking))', line):
                    frames.append(scrub(line.strip()))
            if frames:
                threads[scrub(tag[1])] = frames
        if threads:
            sections.append({'pid': int(head[1]), 'device_time': head[2], 'threads': threads})
    return sections


def collect_stacks(ids):
    readings = {}
    for name, cmd in [('activity', ('shell', 'dumpsys', 'activity', 'lastanr-traces')),
                      ('dropbox', ('shell', 'dumpsys', 'dropbox', '--print', 'data_app_anr'))]:
        readings[name] = process_stacks(adb(*cmd, timeout=45), ids)
        if any('main' in s['threads'] for s in readings[name]):
            return readings
    # Certains builds ne publient les piles ART que dans les fichiers ANR du
    # bugreport. Aucune autre partie du rapport, ni le ZIP, n'est exportée.
    with tempfile.TemporaryDirectory(dir=os.environ['RUNNER_TEMP']) as work:
        archive = Path(work) / 'android.zip'
        try:
            subprocess.run(['adb', 'bugreport', str(archive)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=180)
        except (subprocess.TimeoutExpired, OSError):
            pass
        readings['bugreport'] = []
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as z:
                for info in z.infolist():
                    if '/data/anr/' in info.filename and 0 < info.file_size <= 64*1024*1024:
                        readings['bugreport'].extend(process_stacks(z.read(info).decode('utf-8','replace'), ids))
    return readings


def record_launches(apk, folder):
    # Intercepter le résultat des appels DÉJÀ faits par le pilote. Cela conserve
    # ses 700 ms après HOME et évite qu'une sonde supplémentaire change le cas.
    sys.path.insert(0, str(KIT))
    import device_smoke as smoke
    original = smoke.adb
    foreground = smoke.is_foreground
    operations = []
    phase = 'initial'

    def observed(*args, **kwargs):
        nonlocal phase
        action = None
        if args[:3] == ('shell', 'am', 'force-stop'):
            phase, action = 'cold', 'force-stop'
        elif args == ('shell', 'input', 'keyevent', 'KEYCODE_HOME'):
            phase, action = 'home', 'HOME'
        elif args[:4] == ('shell', 'am', 'start', '-W'):
            phase, action = ('warm' if phase == 'home' else 'cold'), 'start-W'
        elif args == ('shell', 'pidof', '-s', PKG):
            action = 'pidof'
        begin = time.time_ns()
        result = original(*args, **kwargs)
        if action:
            item = {'phase':phase, 'action':action, 'host_start_ns':begin, 'host_end_ns':time.time_ns()}
            if action == 'pidof':
                item['pid'] = int(result) if result.isdigit() else None
            if action == 'start-W':
                item['reply'] = dict(re.findall(r'(?m)^(Status|LaunchState|WaitTime|TotalTime):\s*(\S+)', result))
            operations.append(item)
        return result

    def observed_foreground(package):
        value = foreground(package)
        operations.append({'phase':phase, 'action':'foreground', 'value':value, 'host_end_ns':time.time_ns()})
        return value

    with patch.object(smoke, 'adb', observed), patch.object(smoke, 'is_foreground', observed_foreground), \
         patch.object(sys, 'argv', ['device_smoke.py', '--apk', str(apk), '--package', PKG,
                                    '--count', '1', '--out', str(folder/'launches')]):
        try:
            return smoke.main()
        finally:
            write(folder/'operations.json', operations)


def events_now():
    return package_events(adb('logcat','-b','events','-v','epoch','-d','-s',*EVENTS))


def main(apk, out):
    if adb('shell', 'getprop', 'ro.kernel.qemu').strip() != '1':
        raise SystemExit('AVD de test requis')
    out.mkdir(parents=True, exist_ok=True)
    for number in range(1, 4):
        folder = out / str(number)
        folder.mkdir()
        before = exit_records(adb('shell', 'dumpsys', 'activity', 'exit-info', PKG))
        # Une seule paire, avec les mêmes commandes, sommeil HOME et contrôles
        # PID que l'essai 1 de la qualification initiale. Aucun sondage concurrent.
        start = datetime.now(timezone.utc).isoformat()
        previous_events = {(e['tag'],e['pid'],e['device_epoch_s']) for e in events_now()}
        clock_start = time.time_ns()
        boundary = adb('shell', 'date', '+%s.%N').strip()
        if not re.fullmatch(r'\d+\.\d+', boundary):
            boundary = adb('shell', 'date', '+%s').strip()
        clock_end = time.time_ns()
        status = record_launches(apk, folder)
        rows_file = folder/'launches/launches.csv'
        if not rows_file.exists():
            raise RuntimeError('Les commandes de démarrage ne sont pas attestées')
        with rows_file.open() as rows:
            kinds = [r['kind'] for r in csv.DictReader(rows)]
        if kinds != ['cold', 'warm']:
            raise RuntimeError('Paire de lancements incomplète')
        after = exit_records(adb('shell', 'dumpsys', 'activity', 'exit-info', PKG))
        seen = {(r['pid'],r['device_time'],r['reason_code']) for r in before}
        new = [r for r in after if (r['pid'],r['device_time'],r['reason_code']) not in seen]
        events = [e for e in events_now() if (e['tag'],e['pid'],e['device_epoch_s']) not in previous_events]
        ids = {e['pid'] for e in events if e['tag']=='am_anr'} | {r['pid'] for r in new if r['reason_code']==6}
        record = {'attempt':number, 'utc_start':start,'device_epoch_start':boundary,
                  'host_device_clock_bracket_ns':[clock_start,clock_end],
                  'utc_end':datetime.now(timezone.utc).isoformat(),'smoke_return':status,
                  'new_exit_records':new,'package_events':events,'anr_pids':sorted(ids)}
        write(folder/'events.json', record)
        if ids:
            record['last_anr'] = last_anr(adb('shell','dumpsys','activity','lastanr'), ids)
            write(folder/'events.json', record)
            stacks = collect_stacks(ids)
            write(folder/'stacks.json', stacks)
            main_seen = any('main' in s['threads'] for v in stacks.values() for s in v)
            print(f'ANR observée, essai {number}, PIDs {sorted(ids)}, pile main collectée : {main_seen}')
            if main_seen:
                return
        else:
            print(f'Essai {number} : aucune nouvelle ANR attribuée au paquet')
        if number < 3:
            time.sleep(1)
    print('Trois essais terminés. Consulter events.json pour les causes documentées et les limites de collecte.')


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]))
