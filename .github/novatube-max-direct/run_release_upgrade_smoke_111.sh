#!/usr/bin/env bash
# Un téléphone virtuel neuf reçoit d’abord la version publique précédente,
# puis la véritable mise à jour signée. Aucune donnée privée n’est injectée.
set -euo pipefail
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK manquant}}
export PATH="$sdk/platform-tools:$sdk/emulator:$PATH"
export ANDROID_SERIAL=emulator-5554
export ANDROID_AVD_HOME="$RUNNER_TEMP/upgrade-avds"
export SMOKE_OUT="$RUNNER_TEMP/upgrade-smoke"
mkdir -p "$ANDROID_AVD_HOME" "$SMOKE_OUT"
image='system-images;android-34;google_apis;x86_64'
sdkmanager emulator platform-tools "$image"
printf 'no\n' | avdmanager create avd --force --name nova-upgrade --package "$image" --device pixel_2
emulator -avd nova-upgrade -port 5554 -no-window -no-snapshot -no-boot-anim -no-audio -no-metrics \
  -gpu swiftshader -accel on -memory 3072 -cores 2 -camera-front none -camera-back none > "$SMOKE_OUT/emulator.log" 2>&1 &
emulator_pid=$!
trap 'adb emu kill >/dev/null 2>&1 || true; kill "$emulator_pid" 2>/dev/null || true' EXIT
for ((i=0;i<180;i++)); do
  kill -0 "$emulator_pid"
  [[ $(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') == 1 ]] && break
  sleep 2
done
[[ $(adb shell getprop sys.boot_completed | tr -d '\r') == 1 ]]
for setting in animator_duration_scale window_animation_scale transition_animation_scale; do
  adb shell settings put global "$setting" 0
done
adb shell settings put system screen_off_timeout 600000
adb shell settings put system accelerometer_rotation 0
adb shell settings put system user_rotation 0
adb shell wm size 1080x1920
adb shell wm density 320
adb shell svc power stayon true
adb shell cmd connectivity airplane-mode enable
adb shell svc wifi disable
adb shell svc data disable
adb shell input keyevent KEYCODE_WAKEUP
adb shell wm dismiss-keyguard
adb shell getprop ro.build.version.release > "$SMOKE_OUT/android-version.txt"
adb shell pm list features > "$SMOKE_OUT/features.txt"
python3 "$DIR/release_upgrade_smoke_111.py"
