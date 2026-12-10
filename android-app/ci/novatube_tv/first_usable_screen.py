#!/usr/bin/env python3
"""Mesure externe de la première commande accessible sur un AVD déjà démarré et isolé."""

import json
import re
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path


# Identifier une vraie commande d'écran. Aucun identifiant d'appareil ni texte libre n'est enregistré.
MARKERS = {
    'NOVATUBE MAX': [('source M3U', r'\bm3u\b'), ('source Xtream', r'\bxtream\b')],
    'TiviMate': [('agreement screen', r'^(?:(?:i (?:agree|accept)|accept (?:the )?terms)\b.*|accept|agree|do not agree|decline)$'),
                 ('playlist setup', r'^(?:add (?:a |your )?playlist|m3u playlist)$'),
                 ('initial menu', r'^(?:tv guide|settings|playlists)$')],
    'Smart IPTV': [('setup menu', r'^(?:settings|setup|playlists?|add playlist|device info)$'),
                   ('network error control', r'^(?:retry|try again)$')],
}
DUMP = '/data/local/tmp/novatube-first-usable.xml'
ROUNDS = 5


def adb(*args, timeout=9):
    return subprocess.check_output(['adb', *args], text=True, errors='replace', timeout=timeout,
                                   stderr=subprocess.DEVNULL).strip()


def snapshot(name, package):
    # Retirer le fichier précédent : un échec en transition ne doit jamais recycler un arbre ancien.
    adb('shell', 'rm', '-f', DUMP)
    adb('shell', 'uiautomator', 'dump', DUMP, timeout=6)
    root = ET.fromstring(adb('exec-out', 'cat', DUMP))
    controls, focus = [], None
    for node in root.iter('node'):
        if node.get('package') != package or node.get('enabled') != 'true':
            continue
        coords = list(map(int, re.findall(r'\d+', node.get('bounds', ''))))
        if len(coords) != 4 or coords[0] >= coords[2] or coords[1] >= coords[3]:
            continue
        if node.get('focused') == 'true':
            focus = (node.get('resource-id'), node.get('class'), tuple(coords))
        if node.get('clickable') != 'true' and node.get('focusable') != 'true':
            continue
        desc = list(node.iter('node'))
        # Un conteneur racine focalisable n'est pas une preuve de bouton accessible.
        if len(desc) > 5:
            continue
        for label in desc:
            for raw in (label.get('text', ''), label.get('content-desc', '')):
                value = ' '.join(raw.lower().split())
                for key, pattern in MARKERS[name]:
                    if re.search(pattern, value) and key not in controls:
                        controls.append(key)
    return controls, focus


def measure(name, app):
    pkg = app['package']
    adb('shell', 'input', 'keyevent', 'KEYCODE_HOME')
    adb('shell', 'am', 'force-stop', pkg)
    if subprocess.run(['adb', 'shell', 'pidof', pkg], capture_output=True, timeout=6).stdout.strip():
        raise RuntimeError('Le processus était déjà présent')
    start = time.monotonic()
    cmd = ['adb', 'shell', 'am', 'start', '-a', 'android.intent.action.MAIN', '-c',
           'android.intent.category.' + app['launcher_category'], '-f', '0x10200000', '-n', app['component']]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until = start + 18
        while time.monotonic() < until:
            if proc.poll() not in (0, None):
                raise RuntimeError('La commande de démarrage a échoué')
            try:
                controls, before = snapshot(name, pkg)
            except (subprocess.SubprocessError, ET.ParseError):
                continue
            if not controls:
                continue
            seen = round((time.monotonic() - start) * 1000)
            # Uniquement des directions. Aucune validation d'accord, achat ou envoi de formulaire.
            for key in ('KEYCODE_DPAD_RIGHT', 'KEYCODE_DPAD_DOWN', 'KEYCODE_DPAD_LEFT'):
                adb('shell', 'input', 'keyevent', key)
                try:
                    after_controls, after = snapshot(name, pkg)
                except (subprocess.SubprocessError, ET.ParseError):
                    continue
                if after is not None and after != before and after_controls:
                    return {'control_seen_upper_ms': seen, 'screen': controls[0],
                            'navigation': 'D-pad focus changed',
                            'dpad_response_verified_upper_ms': round((time.monotonic() - start) * 1000)}
            return {'control_seen_upper_ms': seen, 'screen': controls[0],
                    'navigation': 'enabled control exposed; D-pad response unverified'}
        return {'unavailable': 'No recognized enabled on-screen control in this player’s accessibility tree'}
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=5)


def main():
    out = Path(sys.argv[1])
    launch = json.loads((out / 'launch.json').read_text())
    report = {'device': launch['device'], 'clock': 'host monotonic, upper bound at completed UI observation',
              'case': 'Cold launch without configured playlist. Agreement and network-error controls are labeled separately.',
              'apps': {name: {'version': app.get('version_name'), 'trials': []}
                       for name, app in launch['apps'].items() if name in MARKERS}}
    available = []
    for name in report['apps']:
        app = launch['apps'][name]
        if app.get('component') and not app.get('unavailable'):
            available.append(name)
        else:
            report['apps'][name]['unavailable'] = app.get('unavailable', 'No installed launcher')
    dest = out / 'first-usable-screen.json'
    for turn in range(ROUNDS):
        if not available:
            break
        offset = turn % len(available)
        for name in available[offset:] + available[:offset]:
            try:
                result = measure(name, launch['apps'][name])
            except (OSError, RuntimeError, subprocess.SubprocessError) as err:
                result = {'unavailable': str(err)}
            report['apps'][name]['trials'].append({'round': turn + 1, **result})
            dest.write_text(json.dumps(report, indent=2) + '\n')
    for app in report['apps'].values():
        app['by_screen'] = {}
        for screen in sorted({r['screen'] for r in app['trials'] if 'screen' in r}):
            rows = [r for r in app['trials'] if r.get('screen') == screen]
            observed = [r['control_seen_upper_ms'] for r in rows]
            navigated = [r['dpad_response_verified_upper_ms'] for r in rows if 'dpad_response_verified_upper_ms' in r]
            app['by_screen'][screen] = {'observed': len(observed), 'median_control_upper_ms': statistics.median(observed),
                                        'max_control_upper_ms': max(observed), 'navigation_verified': len(navigated),
                                        'median_navigation_upper_ms': statistics.median(navigated) if navigated else None,
                                        'max_navigation_upper_ms': max(navigated) if navigated else None}
    dest.write_text(json.dumps(report, indent=2) + '\n')
    adb('shell', 'rm', '-f', DUMP)
    print(json.dumps({name: app['by_screen'] for name, app in report['apps'].items()}, indent=2))


if __name__ == '__main__':
    main()
