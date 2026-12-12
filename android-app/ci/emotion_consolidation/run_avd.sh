#!/usr/bin/env bash
# Comparaison des octets exacts sur un AVD jetable. Aucun appareil client.
set -euo pipefail
candidate="$(readlink -f "${1:?candidat requis}")"
baseline="$(readlink -f "${2:?référence requise}")"
out="$(mkdir -p "${3:?preuves requises}" && readlink -f "$3")"
profile="${4:?phone ou tv requis}"
scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
work="${RUNNER_TEMP:?runner éphémère requis}/emotion-consolidation-$profile"
mkdir -p "$work"
sdk="${ANDROID_HOME:?SDK requis}"
serial=emulator-5554
case "$profile" in
  phone) image='system-images;android-30;google_apis;x86_64'; model=pixel_2 ;;
  tv) image='system-images;android-36;android-tv;x86_64'; model=tv_1080p ;;
  *) exit 2 ;;
esac
children=()
cleanup() {
  status=$?
  adb -s "$serial" emu kill >/dev/null 2>&1 || true
  for child in "${children[@]}"; do kill "$child" >/dev/null 2>&1 || true; done
  printf '%s\n' "$status" > "$out/exit-code.txt"
  exit "$status"
}
trap cleanup EXIT
test -r /dev/kvm
sdkmanager platform-tools emulator 'build-tools;36.0.0' "$image" </dev/null > "$work/sdk-install.txt" 2>&1
(cd "$candidate" && sha256sum --check SHA256SUMS.txt)
baseline_apk="$baseline/Emotion-TV-Test-7.apk"
test "$(sha256sum "$baseline_apk" | cut -d' ' -f1)" = '6a2b73677762cec43e97325cfb2bbe4360aeeaa58c0a05202a6a500719131208'
python3 "$scripts/qa/witness_server.py" --directory "$work/fixture" --idle-first > "$work/fixture.log" 2>&1 &
children+=("$!")
python3 "$scripts/qa/local_fixture_proxy.py" --stats "$work/proxy.json" > "$work/proxy.log" 2>&1 &
children+=("$!")
export ANDROID_AVD_HOME="$work/avd"
mkdir -p "$ANDROID_AVD_HOME"
printf 'no\n' | avdmanager create avd --force --name emotion_consolidation --package "$image" --device "$model" > "$work/avd-create.txt" 2>&1
"$sdk/emulator/emulator" -avd emotion_consolidation -port 5554 -no-window -no-snapshot \
  -wipe-data -no-boot-anim -no-audio -gpu swiftshader -accel on -memory 3072 -cores 2 \
  -dns-server 127.0.0.1 -http-proxy http://127.0.0.1:18479 -camera-back none -camera-front none \
  > "$work/emulator.txt" 2>&1 &
children+=("$!")
booted=false
for ((i=0;i<180;i++)); do
  if [[ "$(adb -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == 1 ]]; then booted=true; break; fi
  sleep 3
done
test "$booted" = true
python3 "$scripts/qa/verify_device_proxy.py" --serial "$serial" --profile "$profile" --stats "$work/proxy.json" --out "$out/network-qualification.json"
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
preview_status=0
python3 "$scripts/qa/consolidation_proof.py" --serial "$serial" --profile "$profile" \
  --candidate "$candidate/Emotion-TV-internal-candidate.apk" --build "$candidate/build.json" \
  --baseline "$baseline_apk" --source "$work/fixture/playlist-url.txt" \
  --server-stats "$work/fixture/server-stats.json" --out "$out" --repetitions 20 || preview_status=$?
application_status=0
python3 "$scripts/qa/application_checks.py" --serial "$serial" --profile "$profile" \
  --out "$out/application" --build "$candidate/build.json" || application_status=$?
if [[ "$preview_status" != 0 || "$application_status" != 0 ]]; then exit 1; fi
