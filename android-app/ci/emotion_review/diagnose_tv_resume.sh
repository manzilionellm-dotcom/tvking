#!/usr/bin/env bash
# Diagnostic isolé : APK 5 inchangé, même AVD/SwiftShader que la régression.
# Le bugreport brut reste hors artefact ; seules les piles utiles expurgées sortent.
set -euo pipefail
apk="$(readlink -f "${1:?APK requis}")"
out="$(mkdir -p "${2:?preuves requises}" && readlink -f "$2")"
scripts="$(cd "$(dirname "$0")" && pwd)"
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK Android absent}}"
raw="$(mktemp -d "${RUNNER_TEMP:?Runner temporaire requis}/emotion-anr.XXXXXX")"
serial=emulator-5554
emu_pid=''
expected_sha=88230d1368cafc9f0321b3e4e086456b4d5c6fb5cf5e67ad48caf3d1b492372a
adb() { timeout 30 "$sdk/platform-tools/adb" "$@"; }

# Une seule fonction d'expurgation pour les journaux et les piles natives.
cat > "$raw/redact.py" <<'PY'
import re

def redact(text):
    text = re.sub(r'(?s)-----BEGIN [^-]*(?:PRIVATE|PUBLIC) KEY-----.*?-----END [^-]*KEY-----', '[key redacted]', text)
    text = re.sub(r'(?im)^.*\b(?:authorization|bearer|cookie|password|passwd|secret|token|(?:access|refresh|auth)[_ -]?token|client[_ -]?secret|api[_ -]?key|adbkey|pubkey|public[_ ]key|private[_ ]key|ssid|bssid)\b.*$', '[sensitive line redacted]', text)
    text = re.sub(r'(?i)\b[a-z][a-z0-9+.-]{1,15}://[^\s\"\'<>]+', '[URL redacted]', text)
    text = re.sub(r'\b(?:gh[pousr]_[A-Za-z0-9]+|github_pat_[A-Za-z0-9_]+|AKIA[A-Z0-9]{16})\b', '[credential redacted]', text)
    text = re.sub(r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b', '[JWT redacted]', text)
    text = re.sub(r'[A-Za-z0-9+/_=-]{120,}', '[encoded value redacted]', text)
    return re.sub(r'\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b', '[device id redacted]', text)
PY

cleanup() {
  status=$?
  trap - EXIT
  if [[ -n "$emu_pid" ]]; then
    timeout 10 adb -s "$serial" emu kill >/dev/null 2>&1 || true
    kill "$emu_pid" >/dev/null 2>&1 || true
  fi
  # Aucun bugreport, XML complet, capture, ni fichier binaire brut n'est publié.
  python3 - "$raw" "$out" "$status" <<'PY'
import pathlib, sys
raw, out = map(pathlib.Path, sys.argv[1:3])
sys.path.insert(0, str(raw))
from redact import redact
for name in ('sdk-install.txt', 'avd-create.txt', 'emulator.txt', 'signature.txt',
             'badging.txt', 'install.txt', 'installed-sha256.txt', 'device.txt'):
    file = raw / name
    if file.is_file():
        (out / name).write_text(redact(file.read_text(errors='replace')))
(out / 'exit-code.txt').write_text(sys.argv[3] + '\n')
PY
  rm -rf -- "$raw"
  exit "$status"
}
trap cleanup EXIT

printf '%s  %s\n' "$expected_sha" "$apk" | sha256sum -c > "$out/apk-integrity.txt"
timeout 420 sdkmanager platform-tools emulator 'build-tools;36.0.0' \
  'system-images;android-36;android-tv;x86_64' </dev/null > "$raw/sdk-install.txt" 2>&1
timeout 60 "$sdk/build-tools/36.0.0/apksigner" verify --verbose --print-certs "$apk" > "$raw/signature.txt"
timeout 60 "$sdk/build-tools/36.0.0/aapt2" dump badging "$apk" > "$raw/badging.txt"
grep -Fq "name='com.manzilionellm.tvking.emotionreview2' versionCode='5' versionName='0.4.0-emotion-test.2'" "$raw/badging.txt"
grep -Fq "application-label:'Emotion TV (test 2)'" "$raw/badging.txt"
grep -Fq 'leanback-launchable-activity:' "$raw/badging.txt"
printf 'no\n' | timeout 60 avdmanager create avd --force --name emotion_review \
  --package 'system-images;android-36;android-tv;x86_64' --device tv_1080p > "$raw/avd-create.txt" 2>&1
"$sdk/emulator/emulator" -avd emotion_review -port 5554 \
  -no-window -no-audio -no-snapshot -wipe-data -no-boot-anim \
  -gpu swiftshader -accel on -memory 3072 -cores 2 \
  -camera-back none -camera-front none > "$raw/emulator.txt" 2>&1 &
emu_pid=$!
booted=false
boot_deadline=$((SECONDS + 360))
while ((SECONDS < boot_deadline)); do
  kill -0 "$emu_pid"
  if [[ "$(timeout 5 adb -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == 1 ]]; then
    booted=true
    break
  fi
  sleep 3
done
test "$booted" = true
timeout 30 adb -s "$serial" wait-for-device
test "$(adb -s "$serial" shell getprop ro.kernel.qemu | tr -d '\r')" = 1
test "$(adb -s "$serial" shell getprop ro.build.version.sdk | tr -d '\r')" = 36
adb -s "$serial" shell pm list features > "$raw/device.txt"
grep -Fq android.software.leanback "$raw/device.txt"
adb -s "$serial" shell wm size 1920x1080
adb -s "$serial" shell wm density 240
adb -s "$serial" shell svc power stayon true
adb -s "$serial" shell settings put global window_animation_scale 0
adb -s "$serial" shell settings put global transition_animation_scale 0
adb -s "$serial" shell settings put global animator_duration_scale 1
adb -s "$serial" shell settings put system show_touches 0
adb -s "$serial" shell settings put system pointer_location 0
adb -s "$serial" shell input keyevent KEYCODE_WAKEUP
adb -s "$serial" shell input keyevent KEYCODE_MENU
timeout 90 adb -s "$serial" install --no-streaming "$apk" > "$raw/install.txt" 2>&1
grep -q Success "$raw/install.txt"
installed="$(adb -s "$serial" shell pm path com.manzilionellm.tvking.emotionreview2 | tr -d '\r' | sed -n 's/^package://p')"
test -n "$installed"
adb -s "$serial" shell sha256sum "$installed" > "$raw/installed-sha256.txt"
test "$(awk '{print $1}' "$raw/installed-sha256.txt")" = "$expected_sha"

timeout 600 python3 - "$scripts" "$raw" "$out" "$serial" "$expected_sha" <<'PY'
import gzip
import json
import pathlib
import re
import subprocess
import sys
import time
import zipfile

scripts, raw, out = map(pathlib.Path, sys.argv[1:4])
serial, expected_sha = sys.argv[4:6]
sys.path[:0] = [str(raw), str(scripts)]
from redact import redact
from smoke import PACKAGE, Smoke

smoke = Smoke(serial, raw, 'tv')
smoke.component = smoke.adb('shell', 'cmd', 'package', 'resolve-activity', '--brief',
    '-a', 'android.intent.action.MAIN', '-c', 'android.intent.category.LEANBACK_LAUNCHER', PACKAGE).strip().splitlines()[-1]
if not smoke.component.startswith(PACKAGE + '/'):
    raise RuntimeError('Activité TV du candidat introuvable')
report = {'apkSha256': expected_sha, 'versionCode': 5, 'sourceRun': '48766509138',
          'environment': 'AVD Android TV API 36 x86_64, SwiftShader, 1920×1080, density 240',
          'physicalDevice': False, 'cycles': [], 'anrReproduced': False,
          'scope': 'Diagnostic Home puis retour uniquement ; aucune validation du catalogue.'}

def write_report():
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')

def save(name, text):
    (out / name).write_text(redact(text))

def diagnostic(name, action, cycle):
    try:
        text = action()
        save(name, text)
        return text
    except Exception as error:
        cycle.setdefault('diagnosticErrors', []).append(redact(str(error)))
        return ''

def collect_bugreport(pid):
    # Le rapport Android complet peut contenir des identifiants. Ne jamais
    # l'envoyer en artefact : extraire seulement le bloc de pile de notre PID.
    destination = raw / 'bugreport.zip'
    detail = {'requested': True, 'pid': pid, 'traceFiles': []}
    try:
        proc = subprocess.run(['adb', '-s', serial, 'bugreport', str(destination)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
        detail['exitCode'] = proc.returncode
        save('bugreport-collection.txt', proc.stdout.decode(errors='replace'))
    except subprocess.TimeoutExpired as error:
        detail['error'] = 'Collecte bugreport interrompue après 240 secondes'
        save('bugreport-collection.txt', (error.stdout or b'').decode(errors='replace'))
    if not destination.is_file() or not zipfile.is_zipfile(destination):
        detail['traceFound'] = False
        return detail
    seen = set()
    with zipfile.ZipFile(destination) as archive:
        for info in archive.infolist():
            name = info.filename
            if not (('/anr/' in name or '/procexitstore/' in name or
                     pathlib.PurePosixPath(name).name.startswith('bugreport-'))
                    and name.endswith(('.txt', '.gz'))):
                continue
            if info.file_size > 128 * 1024 * 1024:
                continue
            content = archive.read(info)
            if name.endswith('.gz'):
                try:
                    content = gzip.decompress(content)
                except (OSError, EOFError):
                    continue
            text = content.decode(errors='replace')
            for match in re.finditer(r'(?ms)^----- pid ([0-9]+) at [^\n]*\n.*?^----- end \1 -----[^\n]*', text):
                block = match.group(0)
                if match.group(1) != pid or not re.search(r'^Cmd line:\s*' + re.escape(PACKAGE) + r'\s*$', block, re.M):
                    continue
                clean = redact(block)
                if clean in seen:
                    continue
                seen.add(clean)
                filename = f'anr-stack-{len(seen):02d}.txt'
                save(filename, block)
                detail['traceFiles'].append(filename)
    detail['traceFound'] = bool(seen)
    return detail

write_report()
for number in range(1, 4):
    cycle = {'number': number, 'startedUtc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
             'homeDelaySeconds': 2, 'status': 'running'}
    report['cycles'].append(cycle)
    smoke.case_pids.clear()
    smoke.adb('logcat', '-c')
    pid = ''
    try:
        smoke.launch()
        pid = smoke.require_alive()
        cycle['pidBeforeHome'] = pid
        smoke.ready()
        cycle['homeUtc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        smoke.key('KEYCODE_HOME')
        time.sleep(2)
        cycle['returnUtc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        smoke.adb('shell', 'am', 'start', '-W', '-n', smoke.component)
        smoke.ready()
        cycle['pidAfterReturn'] = smoke.require_alive()
        if cycle['pidAfterReturn'] != pid:
            raise RuntimeError('Le processus a été remplacé pendant la reprise')
        cycle['status'] = 'passed'
    except Exception as error:
        cycle.update(status='failed', error=redact(str(error)))
    finally:
        prefix = f'cycle-{number:02d}'
        info = diagnostic(prefix + '-exit-info.txt', lambda: smoke.adb(
            'shell', 'dumpsys', 'activity', 'exit-info', PACKAGE, check=False), cycle)
        diagnostic(prefix + '-app-logcat.txt', smoke.app_log, cycle)
        system = diagnostic(prefix + '-system-lifecycle.txt', lambda: '\n'.join(
            line for line in smoke.adb('logcat', '-d', '-b', 'system', '-b', 'events',
                '-v', 'threadtime', check=False).splitlines()
            if PACKAGE in line or (pid and re.search(r'\b' + re.escape(pid) + r'\b', line))), cycle)
        records = re.split(r'ApplicationExitInfo #[0-9]+:', info)
        anr = any(re.search(r'\bpid=' + re.escape(pid) + r'\b', record)
                  and 'reason=6 (ANR)' in record for record in records) if pid else False
        anr = anr or bool(re.search(r'ANR in ' + re.escape(PACKAGE), system))
        if anr:
            report['anrReproduced'] = True
            cycle['status'] = 'anr'
            write_report()
            try:
                report['bugreport'] = collect_bugreport(pid or smoke.last_pid)
            except Exception as error:
                report['bugreport'] = {'traceFound': False, 'error': redact(str(error))}
        elif cycle.get('diagnosticErrors') and cycle['status'] == 'passed':
            cycle['status'] = 'diagnostic_incomplete'
        write_report()
    print(json.dumps({'cycle': number, 'status': cycle['status'], 'anrReproduced': report['anrReproduced']}), flush=True)
    if report['anrReproduced'] or cycle['status'] != 'passed':
        break

report['completedCycles'] = len(report['cycles'])
report['status'] = 'anr_reproduced' if report['anrReproduced'] else (
    'not_reproduced_in_three_cycles' if len(report['cycles']) == 3 and all(c['status'] == 'passed' for c in report['cycles']) else 'diagnostic_incomplete')
write_report()
raise SystemExit(0 if report['status'] == 'not_reproduced_in_three_cycles' else 1)
PY
