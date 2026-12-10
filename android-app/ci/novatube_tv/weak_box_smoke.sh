#!/usr/bin/env bash
# Compatibilité de la version Android minimale. Émulateur sans compte ni source de chaînes.
set -euo pipefail
apk=$(realpath "$1")
out=$(mkdir -p "$2" && realpath "$2")
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK Android absent}}
image='system-images;android-24;google_apis;x86_64'
pkg=com.sevenmotion.novatube.tv.qa
work=$(mktemp -d)
export ANDROID_AVD_HOME="$work/avds" ANDROID_SERIAL=emulator-5582
mkdir -p "$ANDROID_AVD_HOME"
launcher_pid=''
cleanup() {
  if [[ -n "$launcher_pid" ]]; then
    adb emu kill >/dev/null 2>&1 || true
    kill "$launcher_pid" 2>/dev/null || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT
sdkmanager platform-tools emulator 'build-tools;35.0.0' "$image"
export PATH="$sdk/platform-tools:$sdk/build-tools/35.0.0:$PATH"
apksigner verify --print-certs "$apk" > "$out/signature.txt"
aapt dump badging "$apk" > "$work/badging.txt"
grep -q "^package: name='$pkg'" "$work/badging.txt"
activity=$(sed -n "s/^leanback-launchable-activity: name='\([^']*\)'.*/\1/p" "$work/badging.txt" | head -1)
[[ -n "$activity" ]]
printf 'no\n' | avdmanager create avd --force --name novatube-api24 --package "$image" --device tv_1080p
"$sdk/emulator/emulator" -avd novatube-api24 -port 5582 -no-window -no-audio -no-snapshot \
  -gpu swiftshader -accel on -memory 1024 -cores 2 -no-boot-anim > "$work/emulator.log" 2>&1 &
launcher_pid=$!
for ((i=0;i<180;i++)); do
  if ! kill -0 "$launcher_pid" 2>/dev/null; then tail -60 "$work/emulator.log" >&2; exit 1; fi
  if [[ $(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') == 1 ]]; then break; fi
  sleep 2
done
[[ $(adb shell getprop sys.boot_completed | tr -d '\r') == 1 ]]
[[ $(adb shell getprop ro.build.version.sdk | tr -d '\r') == 24 ]]
adb root
adb wait-for-device
[[ $(adb shell id -u | tr -d '\r') == 0 ]]
# Tout trafic vers les services réels est bloqué avant la première installation.
for firewall in iptables ip6tables; do
  adb shell "$firewall" -I OUTPUT 1 '!' -o lo -j REJECT
  adb shell "$firewall" -C OUTPUT '!' -o lo -j REJECT
done
adb shell svc power stayon true
adb shell input keyevent KEYCODE_WAKEUP
adb shell input keyevent KEYCODE_MENU
adb shell wm size 1280x720
adb shell wm density 240
for setting in animator_duration_scale transition_animation_scale window_animation_scale; do
  adb shell settings put global "$setting" 0
done
adb install "$apk"
python3 - "$pkg" "$activity" "$out" "$apk" <<'PY'
import hashlib
import json
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

package, activity, output, apk = sys.argv[1:]
report_path = Path(output) / 'weak-box.json'

def adb(*args):
    return subprocess.check_output(['adb', *args], text=True, errors='replace', timeout=60).strip()

def pid():
    for line in adb('shell', 'ps').splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[-1] == package and parts[1].isdigit():
            return int(parts[1])
    return None

def focused():
    output = adb('shell', 'dumpsys', 'window', 'windows')
    return any('mCurrentFocus=' in s and package + '/' in s for s in output.splitlines())

def save():
    report_path.write_text(json.dumps(report, indent=2) + '\n')

report = {'api': 24, 'image': 'google_apis;x86_64', 'ram_config_mib': 1024, 'vcpus': 2,
          'visible_ram': adb('shell', 'head', '-1', '/proc/meminfo'),
          'cpu_online': adb('shell', 'cat', '/sys/devices/system/cpu/online'),
          'fingerprint': adb('shell', 'getprop', 'ro.build.fingerprint'),
          'sha256': hashlib.sha256(Path(apk).read_bytes()).hexdigest(),
          'package': package, 'mode': 'force-stop, empty configured catalog, no network', 'trials': []}
# Les buffers ne contiennent que l’installation de test. Conserver seulement les compteurs d'incident.
adb('logcat', '-b', 'events', '-c')
for attempt in range(11):
    trial = {'attempt': attempt, 'first_install_launch': attempt == 0}
    try:
        adb('shell', 'am', 'force-stop', package)
        if pid() is not None:
            raise RuntimeError('Processus présent après force-stop')
        result = adb('shell', 'am', 'start', '-W', '-a', 'android.intent.action.MAIN',
                     '-c', 'android.intent.category.LEANBACK_LAUNCHER', '-f', '0x10200000',
                     '-n', package + '/' + activity)
        fields = dict(re.findall(r'^([A-Za-z]+):\s*(.*?)\s*$', result, re.M))
        if fields.get('Status') != 'ok' or not fields.get('TotalTime', '').isdecimal():
            raise RuntimeError('Démarrage non mesuré par Android: ' + result[-300:])
        trial['total_time_ms'] = int(fields['TotalTime'])
        if fields.get('WaitTime', '').isdecimal(): trial['wait_time_ms'] = int(fields['WaitTime'])
        initial = pid()
        if not initial or not focused(): raise RuntimeError('PID ou focus absent après lancement')
        time.sleep(2)
        trial['pid_stable_after_2s'] = initial == pid()
        trial['focused_after_2s'] = focused()
        if not trial['pid_stable_after_2s'] or not trial['focused_after_2s']:
            raise RuntimeError('Perte de processus ou du premier plan')
    except (RuntimeError, subprocess.SubprocessError) as err:
        trial['error'] = str(err)
    report['trials'].append(trial)
    save()
lines = adb('logcat', '-b', 'events', '-d', '-v', 'brief', 'am_anr:I', 'am_crash:I', '*:S').splitlines()
report['anr_events'] = sum(package in s and 'am_anr' in s for s in lines)
report['crash_events'] = sum(package in s and 'am_crash' in s for s in lines)
values = [t['total_time_ms'] for t in report['trials'] if not t['first_install_launch'] and 'error' not in t]
report['valid_repeated_cold_starts'] = len(values)
report['median_total_time_ms'] = statistics.median(values) if values else None
save()
print(json.dumps({k:report[k] for k in ['valid_repeated_cold_starts','median_total_time_ms','anr_events','crash_events']}))
if len(values) != 10 or 'error' in report['trials'][0] or report['anr_events'] or report['crash_events']:
    raise SystemExit('Échec du contrôle sur Android 7. Voir weak-box.json.')
PY
