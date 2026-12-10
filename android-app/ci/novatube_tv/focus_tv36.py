"""Five independent cold Android TV launches. No credentials or form submissions."""
import json
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

PACKAGE = 'com.sevenmotion.novatube.tv.qa'
COMPONENT = PACKAGE + '/com.example.tv_king.MainActivity'
DUMP = '/data/local/tmp/focus-tv36.xml'
SHA256 = 'd0af8c11b617597fb1cb2665e53b2ad9d0dea88913437507c7f13159609917ad'
PATTERNS = {
    'welcome_m3u': r'\badd\s+(?:an?\s+)?m3u\s+playlist\b',
    'welcome_xtream': r'\bsign in with xtream codes\b',
    'server': r'\bserver\b',
    'username': r'\buser\s*name\b',
    'password': r'\bpassword\b',
    'm3u_url': r'\bm3u\s+url\b',
}
REQUIRED = {'server', 'username', 'password'}


def adb(*args, timeout=10):
    return subprocess.check_output(['adb', *args], stderr=subprocess.DEVNULL, timeout=timeout)


def markers(raw):
    normalized = ' '.join(raw.lower().split())
    return {name for name, pattern in PATTERNS.items() if re.search(pattern, normalized)}


def snapshot():
    tree_marks, focused = set(), set()
    try:
        adb('shell', 'rm', '-f', DUMP)
        adb('shell', 'uiautomator', 'dump', DUMP, timeout=5)
        root = ET.fromstring(adb('exec-out', 'cat', DUMP))
        for node in root.iter('node'):
            if node.get('package') != PACKAGE:
                continue
            bounds = [int(x) for x in re.findall(r'\d+', node.get('bounds', ''))]
            if len(bounds) != 4 or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
                continue
            local = markers(' '.join([node.get('text',''), node.get('content-desc','')]))
            tree_marks.update(local)
            if node.get('focused') == 'true':
                focused.update(local)
    except (subprocess.SubprocessError, ET.ParseError):
        pass
    ocr_marks = set()
    try:
        png = adb('exec-out', 'screencap', '-p')
        for mode in ('11', '6'):
            ret = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', mode],
                                 input=png, capture_output=True, timeout=8)
            if ret.returncode == 0:
                ocr_marks.update(markers(ret.stdout.decode(errors='replace')))
    except subprocess.SubprocessError:
        pass
    return {'accessibility': sorted(tree_marks), 'ocr': sorted(ocr_marks), 'android_focused_labels': sorted(focused)}


def evidence(row):
    return set(row['accessibility']) | set(row['ocr'])


def trial(idx):
    adb('shell', 'input', 'keyevent', 'KEYCODE_HOME')
    adb('shell', 'am', 'force-stop', PACKAGE)
    pid = subprocess.run(['adb', 'shell', 'pidof', PACKAGE], capture_output=True, timeout=6)
    if pid.returncode != 1 or pid.stdout.strip():
        raise ValueError('process absence unverified')
    adb('shell', 'am', 'start', '-a', 'android.intent.action.MAIN', '-c',
        'android.intent.category.LEANBACK_LAUNCHER', '-f', '0x10200000', '-n', COMPONENT)
    start = time.monotonic()
    report = {'trial': idx, 'cold_process_verified': True, 'sent_keys': [], 'form_observations': []}
    ready = False
    while time.monotonic() - start < 30:
        initial = snapshot()
        if {'welcome_m3u', 'welcome_xtream'} <= evidence(initial):
            ready = True
            break
    report.update(initial=initial, initial_welcome_verified=ready)
    if not ready:
        report['result'] = 'initial_welcome_unverified'
        return report
    for key in ('KEYCODE_DPAD_RIGHT', 'KEYCODE_DPAD_CENTER'):
        adb('shell', 'input', 'keyevent', key)
        report['sent_keys'].append(key)
        time.sleep(0.35)
    seen = set()
    for attempt in range(5):
        row = snapshot()
        report['form_observations'].append(row)
        seen.update(evidence(row))
        if REQUIRED <= seen or 'm3u_url' in seen:
            break
        # A read-only swipe within the form reveals fields below the viewport.
        # It is sent only after Xtream-specific fields actually appeared.
        if attempt in (1, 3) and seen & REQUIRED:
            adb('shell', 'input', 'swipe', '800', '620', '800', '240', '420')
        time.sleep(0.5)
    if (REQUIRED <= seen) and 'm3u_url' not in seen:
        report['result'] = 'xtream_fields_verified'
    elif 'm3u_url' in seen:
        report['result'] = 'm3u_form_opened'
    else:
        report['result'] = 'xtream_fields_unverified'
    return report


def main():
    out = Path(sys.argv[1])
    api = adb('shell', 'getprop', 'ro.build.version.sdk').decode().strip()
    if api != '36':
        raise ValueError('expected Android API 36')
    report = {'device': 'official system-images;android-36;android-tv;x86_64',
              'api': api, 'apk_sha256': SHA256, 'trials': []}
    for idx in range(1, 6):
        try:
            row = trial(idx)
        except (ValueError, subprocess.SubprocessError, OSError) as exc:
            row = {'trial': idx, 'result': 'harness_error', 'error': type(exc).__name__}
        report['trials'].append(row)
        print(json.dumps(row), flush=True)
        (out/'focus-tv36.json').write_text(json.dumps(report, indent=2)+'\n')
    passed = sum(row['result'] == 'xtream_fields_verified' for row in report['trials'])
    report['verified_xtream_out_of_5'] = passed
    (out/'focus-tv36.json').write_text(json.dumps(report, indent=2)+'\n')
    print(f'Confirmed Xtream fields after Right + OK in {passed}/5 cold launches.')
    return int(passed != 5)


if __name__ == '__main__':
    sys.exit(main())
