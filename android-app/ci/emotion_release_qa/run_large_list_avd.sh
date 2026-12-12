#!/usr/bin/env bash
# Même APK signé ; AVD neuf et données synthétiques, aucune compilation.
set -euo pipefail
apk=''
build=''
out=''
profile=''
while [[ $# -gt 0 ]]; do
  case "$1" in
    --apk) apk="${2:?APK requis}"; shift 2 ;;
    --build) build="${2:?métadonnées requises}"; shift 2 ;;
    --out) out="${2:?dossier requis}"; shift 2 ;;
    --profile) profile="${2:?profil requis}"; shift 2 ;;
    *) exit 2 ;;
  esac
done
test -n "$apk" && test -n "$build" && test -n "$out" && test -n "$profile"
apk="$(readlink -f "$apk")"
build="$(readlink -f "$build")"
mkdir -p "$out"
out="$(readlink -f "$out")"
scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
common="$scripts/../emotion_consolidation/qa"
work="$(mktemp -d "${RUNNER_TEMP:?runner éphémère requis}/emotion-large-list-$profile.XXXXXX")"
sdk="${ANDROID_HOME:?SDK requis}"
serial=emulator-5554
case "$profile" in
  phone) system_image='system-images;android-30;google_apis;x86_64'; model=pixel_2 ;;
  tv) system_image='system-images;android-36;android-tv;x86_64'; model=tv_1080p ;;
  *) exit 2 ;;
esac
children=()
emulator_started=false
cleanup() {
  status=$?
  if [[ "$emulator_started" == true ]]; then adb -s "$serial" emu kill >/dev/null 2>&1 || true; fi
  for child in "${children[@]}"; do kill "$child" >/dev/null 2>&1 || true; done
  for name in fixture-state.json fixture-metadata.json server-stats.json; do
    if [[ -f "$work/fixture/$name" ]]; then cp "$work/fixture/$name" "$out/$name"; fi
  done
  if [[ -f "$work/proxy.json" ]]; then cp "$work/proxy.json" "$out/proxy-final.json"; fi
  if [[ -f "$work/emulator.txt" ]]; then cp "$work/emulator.txt" "$out/emulator.txt"; fi
  printf '%s\n' "$status" > "$out/exit-code.txt"
  exit "$status"
}
trap cleanup EXIT

# Le fichier de build lie l'identité à ces octets exacts. L'APK est aussi
# re-haché après installation par le robot, depuis son chemin Android réel.
python3 - "$apk" "$build" <<'PY'
import hashlib,json,sys
from pathlib import Path
apk,meta=map(Path,sys.argv[1:])
build=json.loads(meta.read_text())
assert build.get('package') == 'com.manzilionellm.tvking.emotionreview3'
assert build.get('official') is False
assert hashlib.sha256(apk.read_bytes()).hexdigest() == build['sha256']
assert len(build['sourceCommit']) == 40
PY
test -r /dev/kvm
if adb -s "$serial" get-state >/dev/null 2>&1; then
  printf '%s\n' 'Refus : le port AVD prévu est déjà occupé.' >&2
  exit 2
fi
sdkmanager platform-tools emulator "$system_image" </dev/null > "$work/sdk-install.txt" 2>&1
python3 "$scripts/large_list_server.py" --directory "$work/fixture" > "$work/fixture.log" 2>&1 &
children+=("$!")
python3 "$common/local_fixture_proxy.py" --stats "$work/proxy.json" > "$work/proxy.log" 2>&1 &
children+=("$!")
export ANDROID_AVD_HOME="$work/avd"
mkdir -p "$ANDROID_AVD_HOME"
printf 'no\n' | avdmanager create avd --force --name emotion_large_list --package "$system_image" --device "$model" > "$work/avd-create.txt" 2>&1
"$sdk/emulator/emulator" -avd emotion_large_list -port 5554 -no-window -no-snapshot \
  -wipe-data -no-boot-anim -no-audio -gpu swiftshader -accel on -memory 3072 -cores 2 \
  -dns-server 127.0.0.1 -http-proxy http://127.0.0.1:18479 -camera-back none -camera-front none \
  > "$work/emulator.txt" 2>&1 &
children+=("$!")
emulator_started=true
booted=false
for ((i=0;i<180;i++)); do
  if [[ "$(adb -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == 1 ]]; then booted=true; break; fi
  sleep 3
done
test "$booted" = true
python3 "$common/verify_device_proxy.py" --serial "$serial" --profile "$profile" \
  --stats "$work/proxy.json" --out "$out/network-qualification.json"
adb -s "$serial" reverse tcp:18472 tcp:18472
adb -s "$serial" shell svc power stayon true
adb -s "$serial" shell settings put global window_animation_scale 0
adb -s "$serial" shell settings put global transition_animation_scale 0
adb -s "$serial" shell settings put global animator_duration_scale 1
adb -s "$serial" shell settings put system accelerometer_rotation 0
if [[ "$profile" == phone ]]; then
  adb -s "$serial" shell settings put system user_rotation 1
  adb -s "$serial" shell wm size 780x1688
  adb -s "$serial" shell wm density 320
else
  adb -s "$serial" shell settings put system user_rotation 0
  adb -s "$serial" shell wm size 1920x1080
  adb -s "$serial" shell wm density 240
fi
adb -s "$serial" shell input keyevent KEYCODE_WAKEUP
adb -s "$serial" shell input keyevent KEYCODE_MENU
# Aucun uninstall/clear : cette installation est unique sur un AVD neuf.
test -z "$(adb -s "$serial" shell pm path com.manzilionellm.tvking.emotionreview3)"
adb -s "$serial" install --no-streaming "$apk"
python3 "$scripts/large_list_proof.py" --apk "$apk" --build "$build" \
  --profile "$profile" --serial "$serial" --fixture "$work/fixture" --out "$out"
