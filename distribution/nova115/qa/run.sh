#!/usr/bin/env bash
# Démarrage isolé du même émulateur Android TV 36 pour chaque APK et chaque source. Réseau limité à la boucle locale.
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
server_pid=''
emu_user="novatubebench$$"
emu_uid=''
runner_uid=$(id -u)
runner_gid=$(id -g)
cleanup() {
  if [[ -n "$server_pid" ]]; then kill "$server_pid" 2>/dev/null || true; wait "$server_pid" || true; fi
  if [[ -f "$work/emulator.log" ]]; then tail -70 "$work/emulator.log" > "$out/emulator-tail.log"; fi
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

sdkmanager platform-tools emulator 'platforms;android-35' 'build-tools;35.0.0' "$image"
export PATH="$sdk/platform-tools:$sdk/build-tools/35.0.0:$PATH"
export ANDROID_SERIAL="$serial"
apksigner verify --print-certs "$apk" > "$out/certificate.txt"
aapt dump badging "$apk" | sed -n '/^package: /p; /^native-code:/p' > "$out/package.txt"
grep -Fq "name='com.sevenmotion.novatube.tv.dvr'" "$out/package.txt"
grep -Fq "versionName='1.0.15'" "$out/package.txt"
grep -Fq "'x86_64'" "$out/package.txt"
sha256sum "$apk" | cut -d' ' -f1 > "$out/sha256.txt"
# Initialiser la clé utilisée par adbd sur les images TV vierges, avant le démarrage du système.
mkdir -p "$HOME/.android"
if [[ ! -f "$HOME/.android/adbkey" ]]; then adb keygen "$HOME/.android/adbkey"; fi
adb start-server
printf 'no\n' | avdmanager create avd --force --name novatube-launch --package "$image" --device tv_1080p
# Conserver 1024 x 576 dp, limiter la charge du compositeur logiciel sur le runner.
sed -i -E '/^hw.lcd.(width|height|density) *=/d; /^skin.(name|path) *=/d' "$ANDROID_AVD_HOME/novatube-launch.avd/config.ini"
printf '%s\n' hw.lcd.width=960 hw.lcd.height=540 hw.lcd.density=150 skin.name=960x540 >> "$ANDROID_AVD_HOME/novatube-launch.avd/config.ini"
# L'image Android TV officielle est un build user. Isoler le processus émulateur
# sur l'hôte permet de bloquer Internet tout en conservant adb reverse et les mires locales.
sudo useradd --system --no-create-home --home-dir "$work/emu-home" --shell /usr/sbin/nologin "$emu_user"
getent group kvm >/dev/null || sudo groupadd --system kvm
sudo chgrp kvm /dev/kvm
sudo chmod g+rw /dev/kvm
sudo usermod -aG kvm "$emu_user"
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
  -gpu swiftshader -accel on -memory 3072 -feature -Vulkan -cores 2 -no-boot-anim > "$work/emulator.log" 2>&1 &
launcher_pid=$!
for ((i=0;i<180;i++)); do
  if ! kill -0 "$launcher_pid" 2>/dev/null; then tail -60 "$work/emulator.log" >&2; exit 1; fi
  if [[ $(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') == 1 ]]; then break; fi
  sleep 2
done
[[ $(adb shell getprop sys.boot_completed | tr -d '\r') == 1 ]]
adb shell pm list features | tr -d '\r' > "$out/system-features.txt"
grep -Fxq 'feature:android.software.leanback' "$out/system-features.txt"

# Les services window/input/power peuvent encore démarrer après sys.boot_completed.
retry_adb() {
  local try
  for try in {1..15}; do
    if adb shell "$@"; then return 0; fi
    sleep 2
  done
  printf 'Le service Android a échoué après stabilisation : %s\n' "$1" >&2
  return 1
}
retry_adb input keyevent KEYCODE_WAKEUP
# La TV officielle n'affiche pas toujours un keyguard. L'absence de service n'empêche pas l'essai TV.
adb shell wm dismiss-keyguard || true
retry_adb wm size 960x540
retry_adb wm density 150
for setting in animator_duration_scale transition_animation_scale window_animation_scale; do
  retry_adb settings put global "$setting" 0
done
retry_adb svc power stayon true


retry_adb settings put system screen_off_timeout 3600000
test "$(adb shell getprop ro.build.version.sdk | tr -d '\r')" = 36
adb install --no-streaming "$apk"
pkg=com.sevenmotion.novatube.tv.dvr
installed=$(adb shell pm path "$pkg" | tr -d '\r' | sed -n 's/^package://p')
test -n "$installed"
test "$(adb shell sha256sum "$installed" | cut -d ' ' -f1)" = "$(cat "$out/sha256.txt")"
adb shell appops set "$pkg" SCHEDULE_EXACT_ALARM allow
adb shell pm grant "$pkg" android.permission.POST_NOTIFICATIONS
adb shell appops get "$pkg" SCHEDULE_EXACT_ALARM | tee "$out/permissions.txt"
grep -q 'allow' "$out/permissions.txt"
python3 "$here/mire.py" --log "$out/http.csv" > "$out/mire.log" 2>&1 &
server_pid=$!
adb reverse tcp:8080 tcp:8080
sleep 10
kill -0 "$server_pid"
grep -q /n.m3u "$out/mire.log"
if [[ ${CI_SPLIT:-0} == 1 ]]; then
  WAIT_FOR_END=0 python3 -u "$here/dvr.py" "$out"
  # Conserver cet AVD isolé pour le contrôle MediaStore du même enregistrement.
  if [[ ${WAIT_FOR_END:-0} == 1 ]]; then
    { declare -f cleanup; declare -p server_pid launcher_pid emu_uid emu_user work out runner_uid runner_gid serial; echo cleanup; } > "$RUNNER_TEMP/fin-dvr.sh"
    trap - EXIT
  fi
else
  python3 -u "$here/dvr.py" "$out"
fi
