#!/usr/bin/env bash
# Référence exacte, installée uniquement dans un profil Android éphémère.
# Ce script ne compile pas d'application et ne lit aucune liste du propriétaire.
set -euo pipefail
apk="$(readlink -f "${1:?APK requis}")"
out="$(mkdir -p "${2:?preuves requises}" && readlink -f "$2")"
profile="${3:?phone ou tv requis}"
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK absent}}"
package=com.manzilionellm.tvking.emotionreview3
serial=emulator-5554
case "$profile" in
  phone) image='system-images;android-30;google_apis;x86_64'; device=pixel_2 ;;
  tv) image='system-images;android-36;android-tv;x86_64'; device=tv_1080p ;;
  *) exit 2 ;;
esac
emu_pid=''
cleanup() {
  status=$?
  if [[ -n "$emu_pid" ]]; then
    adb -s "$serial" emu kill >/dev/null 2>&1 || true
    kill "$emu_pid" >/dev/null 2>&1 || true
  fi
  # Ne pas conserver les identités ADB dans les preuves partageables.
  rm -f "$out/emulator-private.log"
  printf '%s\n' "$status" > "$out/exit-code.txt"
  exit "$status"
}
trap cleanup EXIT
printf '%s  %s\n' c1f0c12c837f1d62c482c89c95147ccc9e61200afa7dbd264e3e5c61bc222622 "$apk" | sha256sum -c
test "$(stat -c %s "$apk")" = 200356364
sdkmanager platform-tools emulator 'build-tools;36.0.0' "$image" </dev/null > "$out/sdk-install.txt" 2>&1
"$sdk/build-tools/36.0.0/apksigner" verify --verbose --print-certs "$apk" > "$out/signature.txt"
grep -Fq '4da29d222def8e220126b11d008697b649861852a8c055ba46cd109ebe5e3964' "$out/signature.txt"
"$sdk/build-tools/36.0.0/aapt2" dump badging "$apk" > "$out/badging.txt"
grep -Fq "name='$package' versionCode='12' versionName='0.4.0-emotion-test.8'" "$out/badging.txt"
sha256sum "$apk" > "$out/apk-sha256.txt"
printf 'no\n' | avdmanager create avd --force --name emotion_reference --package "$image" --device "$device" > "$out/avd-create.txt" 2>&1
"$sdk/emulator/emulator" -avd emotion_reference -port 5554 -no-window -no-audio -no-snapshot -wipe-data -no-boot-anim -gpu swiftshader -accel on -memory 3072 -cores 2 -dns-server 127.0.0.1 -camera-back none -camera-front none > "$out/emulator-private.log" 2>&1 &
emu_pid=$!
booted=false
for ((i=0; i<120; i++)); do
  kill -0 "$emu_pid"
  if [[ "$(adb -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == 1 ]]; then booted=true; break; fi
  sleep 3
done
test "$booted" = true
test "$(adb -s "$serial" shell getprop ro.kernel.qemu | tr -d '\r')" = 1
adb -s "$serial" shell svc power stayon true
adb -s "$serial" shell settings put global window_animation_scale 0
adb -s "$serial" shell settings put global transition_animation_scale 0
adb -s "$serial" shell settings put global animator_duration_scale 1
adb -s "$serial" shell settings put system accelerometer_rotation 0
if [[ "$profile" == tv ]]; then
  adb -s "$serial" shell wm size 1920x1080
  adb -s "$serial" shell wm density 240
else
  adb -s "$serial" shell wm size 780x1688
  adb -s "$serial" shell wm density 320
  adb -s "$serial" shell settings put system user_rotation 1
fi
adb -s "$serial" shell input keyevent KEYCODE_WAKEUP
adb -s "$serial" shell input keyevent KEYCODE_MENU
adb -s "$serial" install --no-streaming "$apk" > "$out/install.txt" 2>&1
grep -q Success "$out/install.txt"
installed="$(adb -s "$serial" shell pm path "$package" | tr -d '\r' | sed -n 's/^package://p')"
adb -s "$serial" shell sha256sum "$installed" > "$out/installed-sha256.txt"
test "$(awk '{print $1}' "$out/installed-sha256.txt")" = c1f0c12c837f1d62c482c89c95147ccc9e61200afa7dbd264e3e5c61bc222622
adb -s "$serial" shell screenrecord --time-limit 18 --bit-rate 3000000 /sdcard/emotion-reference.mp4 > "$out/recording.txt" 2>&1 &
record_pid=$!
sleep 1
activity="$(sed -n "s/^launchable-activity: name='\([^']*\)'.*/\1/p" "$out/badging.txt" | head -n 1)"
test -n "$activity"
adb -s "$serial" shell am start -W -n "$package/$activity" > "$out/launch.txt"
wait "$record_pid"
adb -s "$serial" pull /sdcard/emotion-reference.mp4 "$out/Emotion-8-reference-$profile.mp4" > "$out/pull.txt" 2>&1
adb -s "$serial" exec-out screencap -p > "$out/Emotion-8-channels-$profile.png"
adb -s "$serial" shell uiautomator dump /sdcard/emotion-reference.xml >/dev/null
adb -s "$serial" pull /sdcard/emotion-reference.xml "$out/channels.xml" >/dev/null 2>&1
python3 - "$out" "$profile" <<'PY'
import json, pathlib, sys, xml.etree.ElementTree as ET
out = pathlib.Path(sys.argv[1])
nodes = ET.parse(out / 'channels.xml').getroot().iter('node')
labels = [n.get('content-desc', '') + ' ' + n.get('text', '') for n in nodes]
visible = any('Chaînes' in text or 'Channels' in text for text in labels)
(out / 'reference.json').write_text(json.dumps({
    'apkSha256': 'c1f0c12c837f1d62c482c89c95147ccc9e61200afa7dbd264e3e5c61bc222622',
    'profile': sys.argv[2], 'physicalDevice': False,
    'freshEphemeralProfile': True, 'channelsVisible': visible,
    'video': f'Emotion-8-reference-{sys.argv[2]}.mp4',
    'benchmark': 'non exécuté par cette capture initiale',
}, indent=2) + '\n')
if not visible:
    raise SystemExit('Écran Chaînes non confirmé : inspecter les preuves')
PY
