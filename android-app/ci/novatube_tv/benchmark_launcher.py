"""Mesure de boîte noire de la fenêtre Android initiale. Aucun flux ni compte employé."""

import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


# Binaires officiels relevés le 10 décembre 2026. Vérifier la révision avant de renouveler ces SHA.
COMPETITORS = {
    'Smart IPTV': ('app.siptv.android', 'https://apk.siptv.app/',
                   '234b9407092910eedc50163d54614543ed42af88e8b85a584d6e658527cfd742'),
    'TiviMate': ('ar.tvplayer.tv', 'https://tivimate.com/apk',
                 'beaebb25bf818450bf496d4cefb16885b190f156815dea280c31eaae0909ee6c'),
}
ROUNDS = 15


def run(*args, timeout=40):
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=timeout, encoding='utf-8', errors='replace')
    if result.returncode:
        raise RuntimeError(f'{args[0]} returned {result.returncode}: {result.stdout[-350:]}')
    return result.stdout.strip()


def shell(*args):
    return run('adb', 'shell', *args)


def process(package):
    # pidof retourne 1 après force-stop, état normal pour un essai à froid.
    result = subprocess.run(['adb', 'shell', 'pidof', package], capture_output=True,
                            text=True, timeout=10)
    if result.returncode not in (0, 1):
        raise RuntimeError('adb indisponible pendant le contrôle du processus')
    return result.stdout.strip()


def foreground(package):
    lines = shell('dumpsys', 'activity', 'activities').splitlines()
    return any(package + '/' in line and ('mResumedActivity:' in line or
               'topResumedActivity=' in line or 'ResumedActivity:' in line) for line in lines)


def install(package, path, expected_hash=None):
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if expected_hash and sha != expected_hash:
        raise RuntimeError('La version publiée a changé. Comparaison non exécutée.')
    cert = re.search(r'certificate SHA-256 digest: ([0-9a-f]+)',
                     run('apksigner', 'verify', '--print-certs', str(path)))
    if not cert:
        raise RuntimeError('Empreinte de certificat manquante')
    info = run('aapt', 'dump', 'badging', str(path))
    meta = re.search(r"^package: name='([^']+)' versionCode='([^']+)' versionName='([^']+)'", info, re.M)
    if not meta or meta[1] != package:
        raise RuntimeError('Identité Android inattendue')
    output = run('adb', 'install', str(path), timeout=100)
    if 'Success' not in output:
        raise RuntimeError(output[-350:])
    component = None
    for category in ('LEANBACK_LAUNCHER', 'LAUNCHER'):
        output = shell('cmd', 'package', 'resolve-activity', '--brief', '-a',
                       'android.intent.action.MAIN', '-c', 'android.intent.category.' + category, package)
        candidates = [s for s in output.splitlines() if s.startswith(package + '/')]
        if candidates:
            component = candidates[-1]
            break
    if not component:
        raise RuntimeError('Aucune activité de lancement Android')
    abi = re.search(r'^\s*primaryCpuAbi=(\S+)', shell('dumpsys', 'package', package), re.M)
    return {'package': package, 'component': component, 'launcher_category': category,
            'installed_cpu_abi': abi[1] if abi else None,
            'version_code': meta[2], 'version_name': meta[3], 'sha256': sha, 'signer_sha256': cert[1]}


def start(app):
    result = shell('am', 'start', '-W', '-a', 'android.intent.action.MAIN', '-c',
                   'android.intent.category.' + app['launcher_category'], '-f', '0x10200000',
                   '-n', app['component'])
    fields = dict(re.findall(r'^([A-Za-z]+):\s*(.*?)\s*$', result, re.M))
    if fields.get('Status') != 'ok':
        raise RuntimeError('Android n’a pas confirmé le démarrage: ' + result[-300:])
    return fields


def preflight(app):
    # À la première ouverture le dialogue Android peut s'afficher après que -W a expiré.
    # Observer l'activité réellement reprise et son processus, sans chronométrer cette initialisation.
    pkg = app['package']
    attempts = app['preflight_attempts'] = []
    for explicit_only in (False, True):
        shell('input', 'keyevent', 'KEYCODE_HOME')
        shell('am', 'force-stop', pkg)
        intent = [] if explicit_only else ['-a', 'android.intent.action.MAIN', '-c',
                  'android.intent.category.' + app['launcher_category'], '-f', '0x10200000']
        android_result = shell('am', 'start', *intent, '-n', app['component'])
        outcome = {'intent': 'explicit component' if explicit_only else 'TV launcher',
                   'android_start_error': 'Error' in android_result, 'foreground_confirmed': False}
        attempts.append(outcome)
        previous = ''
        for _ in range(15):
            pid = process(pkg)
            if pid and foreground(pkg):
                if previous == pid:
                    outcome['foreground_confirmed'] = True
                    return
                previous = pid
            else:
                previous = ''
            time.sleep(1)
    raise RuntimeError('Aucune activité cible stable au premier plan après deux lancements indépendants')


def trial(app, mode):
    package = app['package']
    if mode == 'COLD':
        shell('am', 'force-stop', package)
        if process(package):
            raise RuntimeError('Processus toujours présent avant lancement à froid')
        prior_pid = ''
    else:
        # Provoquer la destruction de l'activité (WARM) ou la conserver (HOT).
        shell('settings', 'put', 'global', 'always_finish_activities', '1' if mode == 'WARM' else '0')
        start(app)
        time.sleep(0.5)
        if not foreground(package):
            raise RuntimeError('L’application n’est pas revenue au premier plan')
        prior_pid = process(package)
        shell('input', 'keyevent', 'KEYCODE_HOME')
        time.sleep(0.5)
        if foreground(package) or not prior_pid or process(package) != prior_pid:
            raise RuntimeError('Activité non masquée ou processus non conservé')
    fields = start(app)
    time.sleep(0.5)
    if fields.get('LaunchState') != mode:
        raise RuntimeError('Classification Android: ' + fields.get('LaunchState', 'non fournie'))
    if not foreground(package) or (prior_pid and process(package) != prior_pid):
        raise RuntimeError('Perte du premier plan ou changement de processus')
    measured = {}
    for key in ('WaitTime', 'TotalTime'):
        value = fields.get(key, '')
        if value.isdecimal():
            measured[key + '_ms'] = int(value)
    if 'WaitTime_ms' not in measured:
        raise RuntimeError('WaitTime indisponible')
    return measured


def summary(trials):
    rows = {}
    for mode in ('COLD', 'WARM', 'HOT'):
        attempts = [t for t in trials if t['mode'] == mode]
        ok = [t for t in attempts if 'error' not in t]
        rows[mode] = {'attempts': len(attempts), 'valid': len(ok)}
        for measure in ('WaitTime_ms', 'TotalTime_ms'):
            values = sorted(t[measure] for t in ok if measure in t)
            if values:
                rows[mode][measure] = {'n': len(values), 'p50': values[math.ceil(0.50*len(values))-1],
                                       'p95': values[math.ceil(0.95*len(values))-1]}
    return rows


def main():
    nova, output, scratch, image = sys.argv[1:]
    path = Path(output) / 'launch.json'
    report = {'device': {'image': image, 'api': shell('getprop', 'ro.build.version.sdk'),
                          'abis': shell('getprop', 'ro.product.cpu.abilist'),
                          'native_bridge': shell('getprop', 'ro.dalvik.vm.native.bridge'),
                          'leanback': 'android.software.leanback' in shell('pm', 'list', 'features'),
                          'memory': shell('head', '-1', '/proc/meminfo'), 'screen': shell('wm', 'size'),
                          'build_fingerprint': shell('getprop', 'ro.build.fingerprint')},
              'case': 'No login or playlist, device network blocked except loopback. TTID/activity only.',
              'rounds': ROUNDS, 'quantile': 'nearest rank', 'apps': {}}
    packages = {'NOVATUBE MAX': ('com.sevenmotion.novatube.tv.qa', None, None), **COMPETITORS}
    active = []
    for name, (package, url, expected) in packages.items():
        app = report['apps'][name] = {'package': package, 'trials': []}
        try:
            binary = Path(nova) if not url else Path(scratch) / (package + '.apk')
            if url:
                app['official_url'] = url
                if name == 'TiviMate':
                    # Ce CDN est la destination HTTPS publiée par tivimate.com/apk.
                    for endpoint in (url, 'https://files.tivimate.com/tivimate.apk'):
                        try:
                            app['resolved_url'] = run(
                                'curl', '--fail', '--location', '--silent', '--show-error',
                                '--proto', '=https', '--proto-redir', '=https', '--retry', '1',
                                '--max-time', '35', '--output', str(binary), '--write-out',
                                '%{url_effective}', endpoint, timeout=80)
                            break
                        except (RuntimeError, subprocess.SubprocessError):
                            if endpoint != url:
                                raise
                else:
                    with urllib.request.urlopen(url, timeout=45) as source, binary.open('wb') as dest:
                        app['resolved_url'] = source.geturl()
                        shutil.copyfileobj(source, dest)
            app.update(install(package, binary, expected))
            active.append(name)
        except (RuntimeError, OSError, subprocess.SubprocessError) as err:
            app['unavailable'] = str(err)
        path.write_text(json.dumps(report, indent=2) + '\n')
    # Écarter la toute première initialisation, y compris les migrations/caches, pour chaque lecteur.
    for name in list(active):
        app = report['apps'][name]
        try:
            preflight(app)
        except (RuntimeError, OSError, subprocess.SubprocessError) as err:
            app['unavailable'] = str(err)
            active.remove(name)
    try:
        for turn in range(ROUNDS):
            if not active:
                break
            offset = turn % len(active)
            for name in active[offset:] + active[:offset]:
                app = report['apps'][name]
                for mode in ('COLD', 'HOT', 'WARM'):
                    row = {'round': turn + 1, 'mode': mode}
                    try:
                        if mode == 'COLD':
                            shell('settings', 'put', 'global', 'always_finish_activities', '0')
                        row.update(trial(app, mode))
                    except (RuntimeError, OSError, subprocess.SubprocessError) as err:
                        row['error'] = str(err)
                    app['trials'].append(row)
                path.write_text(json.dumps(report, indent=2) + '\n')
    finally:
        shell('settings', 'put', 'global', 'always_finish_activities', '0')
        for app in report['apps'].values():
            app['summary'] = summary(app['trials'])
        path.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({name: app.get('unavailable') or app['summary'] for name, app in report['apps'].items()}, indent=2))
    if not report['apps']['NOVATUBE MAX']['summary']['COLD']['valid']:
        raise SystemExit('Aucune mesure à froid valide pour NOVATUBE MAX')


if __name__ == '__main__':
    main()

