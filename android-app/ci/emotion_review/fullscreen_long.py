"""Trente minutes à partir d'une mire claire et animée. Aucun enregistreur."""
import json
import re
import time
from surface_eight import collect


def process_sample(c, mem, row):
    # Valeurs en Kio. Ne pas exporter de dump ni de PID.
    for key, pattern in {
        'pssKb': r'TOTAL PSS:\s*(\d+)',
        'rssKb': r'TOTAL RSS:\s*(\d+)',
        'nativeKb': r'Native Heap:\s*(\d+)',
        'javaKb': r'Java Heap:\s*(\d+)',
        'graphicsKb': r'Graphics:\s*(\d+)',
        'privateOtherKb': r'Private Other:\s*(\d+)',
    }.items():
        m = re.search(pattern, mem)
        if m:
            row[key] = int(m[1])
    # État des pistes AudioTrack du seul processus ciblé. L'AVD est lancé
    # sans sortie audio physique. Ne pas en déduire le volume ou la synchro.
    audio = c.s.adb('shell', 'dumpsys', 'audio', check=False)
    tracks = [line for line in audio.splitlines()
              if 'AudioPlaybackConfiguration' in line and
              re.search(r'u/pid:\s*\d+/' + re.escape(c.pid) + r'\b', line)
              and 'state:' in line and not re.search(r'\d\d:\d\d:\d\d', line)]
    row['audioTracksStarted'] = (sum(bool(re.search(r'\bstate:\s*started\b', item, re.I))
                                     for item in tracks) if tracks else None)


def server_progress(c, start_ns):
    progress = c.out/'sports-progress'
    by_transfer = {}
    if progress.exists():
        for line in progress.read_text().splitlines():
            if not re.fullmatch(r'\d+ \d+ \d+', line):
                continue
            ns, transfer, amount = map(int, line.split())
            row = by_transfer.setdefault(transfer, dict(firstMs=(ns-start_ns)//10**6))
            row.update(lastMs=(ns-start_ns)//10**6, sentBytes=amount)
            if amount >= 2**31:
                row.setdefault('reached2GiBMs', row['lastMs'])
    return list(by_transfer.values())


def media_stats(s, seen):
    # Seules les séries émises par le lecteur QA sont acceptées.
    # Les compteurs de cadence restent par fenêtre, sans extrapolation.
    raw = s.adb('logcat', '-d', '-v', 'epoch', 'EmotionStats:I', '*:S', check=False)
    allowed = (r'size \d+ \d+ (?:renderer_callback|gl_output|direct|relay|preview|native|reported|decoded|fallback|unknown)',
               r'cadence \d+ \d+ \d+', r'view \d+ \d+', r'underrun -?\d+',
               r'source -?\d+ -?\d+ (?:video/[a-z0-9._+-]{1,24}|null) '
               r'(?:null|unknown|SDR|HDR(?:10\+?)?|HLG|PQ|DolbyVision|-?\d+) -?\d+(?:\.\d+)?')
    for line in raw.splitlines():
        m = re.match(r'^\s*(\d+\.\d+)\s+.*\bEmotionStats\s*:\s*(.+?)\s*$', line)
        if m and any(re.fullmatch(pattern, m[2], re.I) for pattern in allowed):
            seen.add((float(m[1]), m[2]))


def stalls(events):
    # Les acquittements sont horodatés côté Android. Un intervalle ouvert
    # ou un changement d'instance ne devient jamais une durée nulle.
    started = {}
    durations = []
    observed_render = set()
    for timestamp, event in sorted(events):
        name, _, action = event.rpartition(' ')
        if action in ('rendered', 'accepted'):
            observed_render.add(name)
        elif name in observed_render and action == 'buffer_on':
            started.setdefault(name, timestamp)
        elif name in started and action == 'buffer_off':
            durations.append(round(1000*(timestamp-started.pop(name))))
    if not observed_render:
        return None
    return dict(completedMs=durations, incomplete=len(started), renderedPlayers=len(observed_render))


def run(c):
    s, proof, data = c.s, c.proof, c.data
    c.save('before-long')
    row = dict(i=1)
    data['trials'].append(row)
    before_preview = c.counts()
    if not c.observed(row, 'sports', c.act(row,'sports'), 1):
        return False
    before = c.counts()
    t = c.act(row,'ok')
    if not c.observed(row,'opening',t,1,full=True):
        return False
    time.sleep(4)
    raw = c.screen()
    (proof/'first.png').write_bytes(raw)
    _, marker = c.measure(raw)
    row.update(first=marker, requests=c.counts())
    if not marker['clear'] or marker['marker']!=1 or c.counts()[1]<=before_preview[1]:
        c.save('no-start')
        return False
    c.logs()
    data['initial'] = {}
    process_sample(c, s.adb('shell','dumpsys','meminfo',s.package,check=False), data['initial'])
    data['startMs'] = c.ms()
    start_ns = time.monotonic_ns()
    events = set(tuple(item) for item in data['logs'])
    probes = set()
    media_stats(s, probes)
    checks = []

    def observe(sample, image, mem):
        frame, test = c.measure(image)
        sample['clear'] = test['clear']
        if sample['sameProcess']:
            process_sample(c, mem, sample)
            second = c.screen()
            other, check = c.measure(second)
            sample['motion'] = c.motion(frame, other)
            sample['pairOk'] = (test['marker'] == check['marker'] == 1 and
                                test['clear'] and check['clear'] and sample['motion'] > .005)
            if not sample['pairOk'] and not any(x.get('pairOk') is False for x in checks):
                (proof/'first-fault-a.png').write_bytes(image)
                (proof/'first-fault-b.png').write_bytes(second)
        else:
            sample['pairOk'] = False
        checks.append(sample)
        media_stats(s, probes)
        data['media3'] = sorted(probes)
        c.logs()
        events.update(tuple(item) for item in data['logs'])
        data.update(sampleCount=len(checks), motionSamples=sum(x['pairOk'] for x in checks),
                    windowMs=c.ms()-data['startMs'], transfers=server_progress(c, start_ns),
                    bufferingAfterFirstRender=stalls(events))
        (proof/'surface.json').write_text(json.dumps(dict(samples=checks)))
        c.save()

    c.save('measuring')
    # La sonde réutilisée appartient à l'AVD et mesure le compositeur.
    # Son nom historique n'intervient ni dans le choix, ni dans l'installation de l'APK.
    result = collect(s,1080,raw,c.pid,observer=observe)
    duration = c.ms()-data['startMs']
    data['windowMs']=duration
    (proof/'surface.json').write_text(json.dumps(result))
    for f in c.out.glob('surface-*.png'):
        f.replace(proof/f.name)
    samples = result['samples']
    last = c.screen()
    _, summary = c.measure(last)
    (proof/'last.png').write_bytes(last)
    data.update(last=summary,requestDelta=c.counts()[1]-before[1],
                sampleCount=len(samples), motionSamples=sum(x['pairOk'] for x in samples),
                transfers=server_progress(c, start_ns))
    # Preuve de fin avant Retour. Aucun logcat brut ni nom de processus.
    status = s.adb('shell','dumpsys','activity','exit-info',s.package,check=False)
    data['exitCodeHints'] = [int(x) for x in re.findall(r'\breason=(\d+)',status)[:4]]
    crash=s.adb('logcat','-d','-b','crash',check=False)
    data['packageInCrashBuffer']=s.package in crash
    data['oomHint']=s.package in crash and 'OutOfMemoryError' in crash
    data['nativeFaultHint']=s.package in crash and 'signal ' in crash
    if data['oomHint']:
        # Familles d'erreurs autorisées uniquement. Aucune valeur libre.
        data['oomFrames'] = [name for name in (
            'DefaultAllocator', 'SampleDataQueue', 'SampleQueue', 'TsExtractor',
            'ByteArrayOutputStream', 'RealBufferedSource', 'Bitmap', 'ImageReader',
            'HttpDataSource', 'OutOfMemoryError', 'StringBuilder', 'ArrayList')
            if name in crash]
        data['allocationBytes'] = [int(x) for x in re.findall(
            r'Failed to allocate a (\d+) byte allocation', crash)[:2]]
    c.logs()
    events.update(tuple(item) for item in data['logs'])
    data['bufferingAfterFirstRender'] = stalls(events)
    data['logsBeforeReturn'] = sorted(events)
    media_stats(s, probes)
    data['media3'] = sorted(probes)
    c.save()
    if samples and samples[-1]['sameProcess']:
        c.s.key('KEYCODE_BACK')
    c.logs()
    # Compteurs du système sans identifiant de session, d'appareil ni adresse.
    raw = s.adb('shell','dumpsys','media.metrics',check=False)
    data['avcCounters']=[]
    for line in raw.splitlines():
        if 'video/avc' not in line:
            continue
        fields = re.findall(r'([a-zA-Z0-9._-]+)\s*=\s*(-?\d+(?:\.\d+)?)',line)
        numeric = {k:float(v) for k,v in fields if re.search(
            r'(?:^|\.)(?:width|height|encoder|frame-rate|frames-(?:total|released|rendered|skipped|dropped)|rendered-frames|dropped-frames|durationUs|video-frames|frames)$', k)}
        if numeric:
            data['avcCounters'].append(numeric)
    data['passed'] = bool(duration>=1800000 and len(samples)>=60 and
            samples[-1]['t'] >= 1800 and not data['packageInCrashBuffer'] and
            all(x['marker']==1 and x['sameProcess'] and x['pairOk'] for x in samples) and
            summary['marker']==1 and summary['clear'] and c.pid==s.require_alive())
    c.save('done')
    return data['passed']

