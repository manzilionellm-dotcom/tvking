#!/usr/bin/env bash
# Mesure identique pour les trois lecteurs, sur une installation vierge par campagne.
set -euo pipefail
apk=$(realpath "$1")
out=$(mkdir -p "$2" && realpath "$2")
here=$(dirname "$(realpath "$0")")
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK Android absent}}
image=${NOVATUBE_LAUNCH_IMAGE:-system-images;android-36;android-tv;x86_64}
export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-1}
work=$(mktemp -d /tmp/novatube-emulator.XXXXXXXX)
export ANDROID_AVD_HOME="$work/avds"
mkdir -p "$ANDROID_AVD_HOME"
serial=emulator-5580
launcher_pid=''
emu_user="novatubebench$$"
emu_uid=''
runner_uid=$(id -u)
runner_gid=$(id -g)
cleanup() {
  if [[ -n "$launcher_pid" ]]; then
    adb -s "$serial" emu kill >/dev/null 2>&1 || true
    kill "$launcher_pid" 2>/dev/null || true
  fi
  if [[ -n "$emu_uid" ]]; then
    sudo pkill -KILL -u "$emu_uid" 2>/dev/null || true
    sudo iptables -w -D OUTPUT -m owner --uid-owner "$emu_uid" '!' -d 127.0.0.0/8 -j REJECT 2>/dev/null || true
    sudo ip6tables -w -D OUTPUT -m owner --uid-owner "$emu_uid" '!' -d ::1/128 -j REJECT 2>/dev/null || true
    sudo userdel "$emu_user" 2>/dev/null || true
    sudo chown -R "$runner_uid:$runner_gid" "$work"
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
# L'image Android TV officielle est un build user. Isoler le processus émulateur
# sur l'hôte permet de bloquer Internet tout en conservant adb reverse et les mires locales.
sudo useradd --system --no-create-home --home-dir "$work/emu-home" --shell /usr/sbin/nologin "$emu_user"
if getent group kvm >/dev/null; then sudo usermod -aG kvm "$emu_user"; fi
emu_uid=$(id -u "$emu_user")
sudo iptables -w -I OUTPUT 1 -m owner --uid-owner "$emu_uid" '!' -d 127.0.0.0/8 -j REJECT
sudo ip6tables -w -I OUTPUT 1 -m owner --uid-owner "$emu_uid" '!' -d ::1/128 -j REJECT
sudo iptables -w -C OUTPUT -m owner --uid-owner "$emu_uid" '!' -d 127.0.0.0/8 -j REJECT
sudo ip6tables -w -C OUTPUT -m owner --uid-owner "$emu_uid" '!' -d ::1/128 -j REJECT
mkdir -p "$work/emu-home/.android" "$work/emu-home/runtime"
chmod 711 "$work"
chmod 700 "$work/emu-home/runtime"
# Les deux processus partagent exclusivement une clé de ce runner éphémère.
cp "$HOME/.android/adbkey" "$work/emu-home/.android/adbkey"
adb pubkey "$HOME/.android/adbkey" > "$work/emu-home/.android/adbkey.pub"
chmod 600 "$work/emu-home/.android/adbkey"
sudo chown -R "$emu_uid" "$work/emu-home" "$ANDROID_AVD_HOME"
sudo -H -u "$emu_user" env XDG_RUNTIME_DIR="$work/emu-home/runtime" \
  ANDROID_SDK_ROOT="$sdk" ANDROID_HOME="$sdk" ANDROID_AVD_HOME="$ANDROID_AVD_HOME" \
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
grep -Fxq 'feature:android.software.leanback' "$out/system-features.txt"

adb shell input keyevent KEYCODE_WAKEUP
adb shell wm dismiss-keyguard
adb shell wm size 1280x720
adb shell wm density 240
for setting in animator_duration_scale transition_animation_scale window_animation_scale; do
  adb shell settings put global "$setting" 0
done
adb shell svc power stayon true
python3 "$here/benchmark_launcher.py" "$apk" "$out" "$work" "$image"
python3 "$here/first_usable_screen.py" "$out"
if [[ -n ${BENCH_VIDEO_AFTER_LAUNCH:-} ]]; then python3 "$BENCH_VIDEO_AFTER_LAUNCH" "$out"; fi
if [[ -n ${BENCH_LOCAL_APK:-} ]]; then
  # Mesures de lecture sur le même moteur compilé avec le serveur d'essai local.
  adb install -r "$BENCH_LOCAL_APK"
  adb shell pm clear com.sevenmotion.novatube.tv.qa
  adb reverse tcp:8788 tcp:8788
  python3 "$here/channel_failure_benchmark.py" "$out"
fi

