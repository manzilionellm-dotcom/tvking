#!/usr/bin/env bash
# Un AVD jetable unique par job ; deux APK installés en série sur cet AVD.
# Les données supprimées appartiennent uniquement au package de revue local.
set -euo pipefail
before="$(readlink -f "${1:?APK8 exact requis}")"
after="$(readlink -f "${2:?APK candidat requis}")"
out="$(mkdir -p "${3:?dossier de preuves requis}" && readlink -f "$3")"
profile="${4:?phone ou tv requis}"
scripts="$(cd "$(dirname "$0")" && pwd)"
work="${RUNNER_TEMP:?RUNNER_TEMP requis}/emotion-mission1-$profile"
mkdir -p "$work"
sdk="${ANDROID_HOME:?SDK Android requis}"
tools="$sdk/build-tools/36.0.0"
serial=emulator-5554
emu_pid=''
media_pid=''
cleanup() {
  code=$?
  if [[ -n "$emu_pid" ]]; then
    adb -s "$serial" emu kill >/dev/null 2>&1 || true
    kill "$emu_pid" >/dev/null 2>&1 || true
  fi
  if [[ -n "$media_pid" ]]; then kill "$media_pid" >/dev/null 2>&1 || true; fi
  printf '%s\n' "$code" > "$out/job-exit-code.txt"
  exit "$code"
}
trap cleanup EXIT
case "$profile" in
  phone) image='system-images;android-30;google_apis;x86_64'; device=pixel_2 ;;
  tv) image='system-images;android-36;android-tv;x86_64'; device=tv_1080p ;;
  *) exit 2 ;;
esac
sdkmanager platform-tools emulator 'build-tools;36.0.0' "$image" </dev/null > "$work/sdk-install.txt" 2>&1
test "$(sha256sum "$before" | cut -d ' ' -f1)" = c1f0c12c837f1d62c482c89c95147ccc9e61200afa7dbd264e3e5c61bc222622
test "$(stat -c '%s' "$before")" = 200356364
for role in before after; do
  apk="$before"
  code=12
  version='0.4.0-emotion-test.8'
  if [[ "$role" == after ]]; then
    apk="$after"
    code=12001
    version='0.4.0-emotion-test.8-fix.1'
  fi
  "$tools/apksigner" verify --verbose --print-certs "$apk" > "$out/$role-signature.txt"
  "$tools/aapt2" dump badging "$apk" > "$work/$role-badging.txt"
  grep -Fq "name='com.manzilionellm.tvking.emotionreview3' versionCode='$code' versionName='$version'" "$work/$role-badging.txt"
  grep -Fq 'leanback-launchable-activity:' "$work/$role-badging.txt"
  python3 - "$apk" "$out/$role-identity.json" "$code" "$version" <<'PY'
import hashlib,json,pathlib,sys
p=pathlib.Path(sys.argv[1])
data={'package':'com.manzilionellm.tvking.emotionreview3','versionCode':int(sys.argv[3]),'versionName':sys.argv[4],
      'sha256':hashlib.file_digest(p.open('rb'),'sha256').hexdigest(),'bytes':p.stat().st_size}
pathlib.Path(sys.argv[2]).write_text(json.dumps(data,indent=2)+'\n')
PY
done
python3 - "$before" "$after" "$out/preserved-design-assets.json" <<'PY'
import hashlib,json,pathlib,sys,zipfile
names=['mark.png','wordmark.png','logo-pulse.png','decor-chemin-des-lanternes.webp','decor-baie-tranquille.webp','decor-petite-serre.webp']
rows=[]
with zipfile.ZipFile(sys.argv[1]) as before, zipfile.ZipFile(sys.argv[2]) as after:
 for name in names:
  path='assets/flutter_assets/assets/emotion/'+name
  a,b=before.read(path),after.read(path)
  rows.append({'asset':name,'same_bytes':a==b,'sha256':hashlib.sha256(a).hexdigest()})
pathlib.Path(sys.argv[3]).write_text(json.dumps(rows,indent=2)+'\n')
if not all(row['same_bytes'] for row in rows): raise SystemExit('Original design resource changed')
PY
after_sha="$(sha256sum "$after" | cut -d ' ' -f1)"
printf 'no\n' | avdmanager create avd --force --name "emotion_mission1_$profile" --package "$image" --device "$device" > "$work/avd-create.txt" 2>&1
"$sdk/emulator/emulator" -avd "emotion_mission1_$profile" -port 5554 -no-window -no-audio -no-snapshot -wipe-data \
  -no-boot-anim -gpu swiftshader -accel on -memory 3072 -cores 2 -dns-server 127.0.0.1 \
  -camera-back none -camera-front none > "$work/emulator.txt" 2>&1 &
emu_pid=$!
booted=false
for ((i=0;i<120;i++)); do
  kill -0 "$emu_pid"
  if [[ "$(adb -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == 1 ]]; then booted=true; break; fi
  sleep 3
done
test "$booted" = true
test "$(adb -s "$serial" shell getprop ro.kernel.qemu | tr -d '\r')" = 1
if [[ "$profile" == tv ]]; then
  adb -s "$serial" shell pm list features | grep -q 'android.software.leanback'
  adb -s "$serial" shell wm size 1920x1080
  adb -s "$serial" shell wm density 240
else
  adb -s "$serial" shell wm size 780x1688
  adb -s "$serial" shell wm density 320
  adb -s "$serial" shell settings put system accelerometer_rotation 0
  adb -s "$serial" shell settings put system user_rotation 1
fi
adb -s "$serial" shell svc power stayon true
adb -s "$serial" shell settings put global window_animation_scale 1
adb -s "$serial" shell settings put global transition_animation_scale 1
adb -s "$serial" shell settings put global animator_duration_scale 1
adb -s "$serial" shell input keyevent KEYCODE_WAKEUP
adb -s "$serial" shell input keyevent KEYCODE_MENU
python3 "$scripts/mission_media.py" --directory "$work/media" > "$work/media-process.txt" 2>&1 &
media_pid=$!
ready=false
for ((i=0;i<60;i++)); do
  kill -0 "$media_pid"
  if [[ -f "$work/media/ready" ]]; then ready=true; break; fi
  sleep 1
done
test "$ready" = true
python3 "$scripts/run_suite.py" --serial "$serial" --profile "$profile" --before "$before" --after "$after" \
  --after-sha "$after_sha" --out "$out" --work "$work" --media "$work/media" \
  --repetitions "${MISSION1_REPETITIONS:-5}" --import-repetitions "${MISSION1_IMPORT_REPETITIONS:-3}"
