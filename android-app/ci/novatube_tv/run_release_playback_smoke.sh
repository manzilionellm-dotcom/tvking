#!/usr/bin/env bash
# Un seul téléphone Android 11, un seul import tactile et une mire synthétique.
# L'APK livré conserve son serveur de production et sa signature. Aucun Atlas local.
set -euo pipefail
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK manquant}}
export PATH="$sdk/platform-tools:$sdk/emulator:$PATH"
export ANDROID_SERIAL=emulator-5554
export ANDROID_AVD_HOME="$RUNNER_TEMP/official-playback-avds"
out="$RUNNER_TEMP/official-playback"
media="$RUNNER_TEMP/official-playback-media"
mkdir -p "$ANDROID_AVD_HOME" "$out" "$media"
image='system-images;android-30;google_apis;x86_64'
sdkmanager emulator platform-tools "$image"
printf 'no\n' | avdmanager create avd --force --name nova-official-playback --package "$image" --device pixel_2
emulator -avd nova-official-playback -port 5554 -no-window -no-snapshot -no-boot-anim -no-audio -no-metrics \
  -gpu swiftshader -accel on -memory 3072 -cores 2 -camera-front none -camera-back none > "$out/emulator.log" 2>&1 &
emulator_pid=$!
trap 'adb emu kill >/dev/null 2>&1 || true; kill "$emulator_pid" 2>/dev/null || true' EXIT
for ((i=0;i<175;i++)); do
  kill -0 "$emulator_pid"
  [[ $(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') == 1 ]] && break
  sleep 2
done
[[ $(adb shell getprop sys.boot_completed | tr -d '\r') == 1 ]]
adb shell settings put system screen_off_timeout 600000
adb shell settings put system accelerometer_rotation 0
adb shell settings put system user_rotation 0
adb shell wm size 1080x1920
adb shell wm density 320
adb shell svc power stayon true
adb shell input keyevent KEYCODE_WAKEUP
adb shell wm dismiss-keyguard
# Seul le serveur média synthétique est redirigé. Le backend de licence reste distant.
adb reverse tcp:18471 tcp:18471
adb shell getprop ro.build.version.release > "$out/android-version.txt"
adb shell getprop ro.build.version.sdk > "$out/android-api.txt"
adb shell pm list features > "$out/features.txt"
adb logcat -c
adb install --no-streaming "$FINAL_APK" > "$out/install.txt"
grep -q Success "$out/install.txt"
package=com.sevenmotion.novatube.tv
adb shell dumpsys package "$package" > "$out/installed-package.txt"
installed=$(adb shell pm path "$package" | tr -d '\r' | sed -n 's/^package://p')
test -n "$installed"
test "$(printf '%s\n' "$installed" | wc -l)" = 1
adb shell sha256sum "$installed" > "$out/installed-apk-sha256.txt"
test "$(cut -d' ' -f1 "$out/installed-apk-sha256.txt" | tr -d '\r')" = "$FINAL_SHA"
# Le script validé d6c3c397 ne touche que les commandes visibles de l'application.
# Ses seuls changements limitent la mire à 1080p fixe et retirent l'autre lecteur.
set +e
python3 android-app/ci/qa4k/rendu.py "$media" "$out" --players novatube
scenario_rc=$?
set -e
printf '%s\n' "$scenario_rc" > "$out/scenario-exit-code.txt"
# Garder également les étapes intermédiaires lorsqu'elles ont réussi.
if [[ -d "$media/novatube-internal" ]]; then cp -a "$media/novatube-internal" "$out/ui-trace"; fi
adb shell uiautomator dump /sdcard/official-playback-final.xml > "$out/final-ui-command.txt" 2>&1 || true
adb shell cat /sdcard/official-playback-final.xml > "$out/final-ui.xml" 2>/dev/null || true
adb shell dumpsys activity activities > "$out/final-activity.txt"
adb shell dumpsys window windows > "$out/final-windows.txt"
adb shell dumpsys display > "$out/final-display.txt"
adb logcat -d -b crash -v brief > "$out/crash-buffer.txt"
adb logcat -d -v threadtime > "$out/logcat.txt"
python3 android-app/ci/novatube_tv/release_playback_smoke_report.py "$out" "$FINAL_SHA"
test "$scenario_rc" = 0
