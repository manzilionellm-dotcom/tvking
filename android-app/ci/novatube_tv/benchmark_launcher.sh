#!/usr/bin/env bash
# Mesure identique pour les trois lecteurs, sur une installation vierge par campagne.
set -euo pipefail
apk=$(realpath "$1")
out=$(mkdir -p "$2" && realpath "$2")
here=$(dirname "$(realpath "$0")")
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK Android absent}}
image=${NOVATUBE_LAUNCH_IMAGE:-system-images;android-36;android-tv;x86_64}
export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-1}
work=$(mktemp -d)
export ANDROID_AVD_HOME="$work/avds"
mkdir -p "$ANDROID_AVD_HOME"
serial=emulator-5580
launcher_pid=''
cleanup() {
  if [[ -n "$launcher_pid" ]]; then
    adb -s "$serial" emu kill >/dev/null 2>&1 || true
    kill "$launcher_pid" 2>/dev/null || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT

sdkmanager platform-tools emulator 'build-tools;35.0.0' "$image"
export PATH="$sdk/platform-tools:$sdk/build-tools/35.0.0:$PATH"
export ANDROID_SERIAL="$serial"
# Initialiser la clé utilisée par adbd sur les images TV vierges, avant le démarrage du système.
mkdir -p "$HOME/.android"
if [[ ! -f "$HOME/.android/adbkey" ]]; then adb keygen "$HOME/.android/adbkey"; fi
adb start-server
printf 'no\n' | avdmanager create avd --force --name novatube-launch --package "$image" --device tv_1080p
"$sdk/emulator/emulator" -avd novatube-launch -port 5580 -no-window -no-audio -no-snapshot \
  -gpu swiftshader -accel on -memory 1536 -cores 2 -no-boot-anim > "$work/emulator.log" 2>&1 &
launcher_pid=$!
for ((i=0;i<180;i++)); do
  if ! kill -0 "$launcher_pid" 2>/dev/null; then tail -60 "$work/emulator.log" >&2; exit 1; fi
  if [[ $(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') == 1 ]]; then break; fi
  sleep 2
done
[[ $(adb shell getprop sys.boot_completed | tr -d '\r') == 1 ]]
adb shell pm list features | tr -d '\r' > "$out/system-features.txt"
if [[ ${BENCH_CHANNEL_ONLY:-0} != 1 ]]; then
  grep -Fxq 'feature:android.software.leanback' "$out/system-features.txt"
fi

adb shell input keyevent KEYCODE_WAKEUP
adb shell wm dismiss-keyguard
adb shell wm size 1280x720
adb shell wm density 240
for setting in animator_duration_scale transition_animation_scale window_animation_scale; do
  adb shell settings put global "$setting" 0
done
adb shell svc power stayon true
# L'app ne joint aucun service externe. Le média de test reste disponible via adb reverse.
adb root
adb wait-for-device
[[ $(adb shell id -u | tr -d '\r') == 0 ]]
for firewall in iptables ip6tables; do
  adb shell "$firewall" -w -I OUTPUT 1 '!' -o lo -j REJECT
  adb shell "$firewall" -w -C OUTPUT '!' -o lo -j REJECT
done
if [[ ${BENCH_CHANNEL_ONLY:-0} != 1 ]]; then
  python3 "$here/benchmark_launcher.py" "$apk" "$out" "$work" "$image"
  python3 "$here/first_usable_screen.py" "$out"
  if [[ -n ${BENCH_VIDEO_AFTER_LAUNCH:-} ]]; then python3 "$BENCH_VIDEO_AFTER_LAUNCH" "$out"; fi
fi
if [[ -n ${BENCH_LOCAL_APK:-} ]]; then
  # Mesures de lecture sur le même moteur compilé avec le serveur d'essai local.
  adb install -r "$BENCH_LOCAL_APK"
  adb shell pm clear com.sevenmotion.novatube.tv.qa
  adb reverse tcp:8788 tcp:8788
  python3 "${BENCH_PLAYBACK_SCRIPT:-$here/channel_failure_benchmark.py}" "$out"
fi

