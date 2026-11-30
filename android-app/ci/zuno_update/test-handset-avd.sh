#!/usr/bin/env bash
# Only disposable GitHub-hosted x86_64 emulators, no credentials or customer sources.
set -euo pipefail
api=${1:?android api}
case "$api" in
  29) tag=default ;;
  35) tag=google_apis ;;
  *) exit 2 ;;
esac
export ANDROID_AVD_HOME="$RUNNER_TEMP/avds-$api"
export ANDROID_SERIAL=emulator-5554
export LAB_VARIANT=manual
mkdir -p "$ANDROID_AVD_HOME" "$RUNNER_TEMP/evidence/api-$api"
test -n "$HANDSET_APK"
if ! command -v tesseract >/dev/null; then sudo apt-get -qq install -y tesseract-ocr; fi
apk="$HANDSET_APK"
root=$(pwd)
bin="$ANDROID_HOME/emulator/emulator"
image="system-images;android-$api;$tag;x86_64"
sudo setfacl -m "u:$(id -un):rw" /dev/kvm
sdkmanager emulator "$image" > "$RUNNER_TEMP/sdk-$api.txt"
avdmanager create avd --force --name "handset_$api" --package "$image" --device pixel_2 <<< no
"$bin" -avd "handset_$api" -port 5554 -no-window -no-audio -no-boot-anim -no-snapshot -no-metrics -gpu swiftshader -accel on -cores 2 -memory 2048 -partition-size 2048 > "$RUNNER_TEMP/start-$api.txt" 2>&1 &
emulator_pid=$!
finish() {
  adb emu kill >/dev/null 2>&1 || true
  for _ in {1..20}; do ! kill -0 "$emulator_pid" 2>/dev/null && break; sleep 1; done
  kill "$emulator_pid" 2>/dev/null || true
}
trap finish EXIT
for _ in {1..100}; do
  if ! kill -0 "$emulator_pid"; then tail -30 "$RUNNER_TEMP/start-$api.txt"; exit 1; fi
  if [[ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ]]; then break; fi
  sleep 3
done
test "$(adb shell getprop sys.boot_completed | tr -d '\r')" = 1
test "$(adb shell getprop ro.build.version.sdk | tr -d '\r')" = "$api"
test "$(adb shell getprop ro.kernel.qemu | tr -d '\r')" = 1
for _ in {1..6}; do
  adb root || true; timeout 20 adb wait-for-device || true
  if [[ "$(adb shell id -u 2>/dev/null | tr -d '\r')" = 0 ]]; then break; fi
done
test "$(adb shell id -u | tr -d '\r')" = 0
adb reverse tcp:18223 tcp:18223
adb shell svc wifi disable
adb shell svc data disable
adb shell svc power stayon true
adb shell settings put system screen_off_timeout 1800000
adb shell settings put secure immersive_mode_confirmations confirmed
adb shell settings put system accelerometer_rotation 0
adb shell settings put system user_rotation 0
adb shell input keyevent KEYCODE_WAKEUP
adb shell wm dismiss-keyguard
pkg=com.sevenmotion.tv.seven_tv
adb install "$apk"
if ((api>=33)); then adb shell pm grant "$pkg" android.permission.POST_NOTIFICATIONS; fi
activity=$(adb shell cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER "$pkg" | tr -d '\r' | tail -1)
[[ "$activity" == "$pkg/"* ]]
export HANDSET_EVIDENCE="$RUNNER_TEMP/evidence/api-$api"
fresh_status=0
if [[ "${LAB_NAV_ONLY:-0}" != 1 ]]; then
  /usr/bin/python3 "$root/android-app/ci/zuno_update/touch_control.py" --fresh || fresh_status=$?
fi
if [[ "${LAB_IME_ONLY:-0}" = 1 ]]; then exit "$fresh_status"; fi
# Create the catalogue and preferences through a genuine launch before seeding a local test channel.
for boot in 1 2; do
  adb shell am start -W -n "$activity"
  ready=0
  for _ in {1..40}; do
    if adb shell test -s "/data/user/0/$pkg/app_flutter/tv_king.db" && adb shell grep -q 'flutter.device.virtual_mac.v1' "/data/user/0/$pkg/shared_prefs/FlutterSharedPreferences.xml"; then
      ready=$((ready+1)); if ((ready>=3)); then break; fi
    else ready=0; fi
    sleep 2
  done
  adb shell am force-stop "$pkg"
  if adb shell test -s "/data/user/0/$pkg/app_flutter/tv_king.db" && adb shell grep -q 'flutter.device.virtual_mac.v1' "/data/user/0/$pkg/shared_prefs/FlutterSharedPreferences.xml"; then break; fi
done
cd "$RUNNER_TEMP/test-fixture"
/usr/bin/python3 "$root/android-app/ci/zuno_update/probe_data.py" seed
export HANDSET_EVIDENCE="$RUNNER_TEMP/evidence/api-$api"
export LAB_API="$api"
/usr/bin/python3 "$root/android-app/ci/zuno_update/touch_control.py"
test "$fresh_status" = 0
