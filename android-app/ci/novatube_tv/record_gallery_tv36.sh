#!/usr/bin/env bash
# Démarrage isolé du même émulateur Android TV 36 pour chaque APK et chaque source.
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

sdkmanager platform-tools emulator 'platforms;android-35' 'build-tools;35.0.0' "$image"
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
retry_adb wm size 1280x720
retry_adb wm density 240
for setting in animator_duration_scale transition_animation_scale window_animation_scale; do
  retry_adb settings put global "$setting" 0
done
retry_adb svc power stayon true

bench=$(realpath "$3")
case_name=$4
expected=$5
echo "$expected  $apk" | sha256sum --check
package_of() {
  aapt dump badging "$1" | sed -n "s/^package: name='\([^']*\)'.*/\1/p"
}
package=$(package_of "$apk")
[[ "$package" == com.sevenmotion.novatube.tv.qa || "$package" == com.sevenmotion.novatube.tv.qa.audio ]]
if [[ -n ${PREVIOUS_APK:-} && -n ${GALLERY_PUBLIC_APK:-} ]]; then
  old_package=$(package_of "$PREVIOUS_APK")
  new_package=$(package_of "$GALLERY_PUBLIC_APK")
  [[ "$old_package" == com.sevenmotion.novatube.tv.qa && "$new_package" == "$package" ]]
  old_cert=$(apksigner verify --print-certs "$PREVIOUS_APK" | awk '/certificate SHA-256 digest:/ {print $NF; exit}')
  new_cert=$(apksigner verify --print-certs "$GALLERY_PUBLIC_APK" | awk '/certificate SHA-256 digest:/ {print $NF; exit}')
  [[ "$old_cert" == 1fff2b87d804552f5af70729ba3b78a32d625cd0e73dc23be5b98d81b5b77cfb ]]
  adb install --no-streaming "$PREVIOUS_APK"
  old_uid=$(adb shell pm list packages -U "$old_package" | tr -d '\r' | awk -v pkg="package:$old_package" '$1==pkg {print $2}')
  [[ "$old_uid" == uid:[0-9]* ]]
  old_path=$(adb shell pm path "$old_package" | tr -d '\r' | sed -n 's/^package://p')
  old_digest=$(adb shell sha256sum "$old_path" | cut -d ' ' -f1)
  [[ "$old_digest" == d0af8c11b617597fb1cb2665e53b2ad9d0dea88913437507c7f13159609917ad ]]
  # -r doit réussir avec l'ancien APK toujours installé. Sur deux packages,
  # on vérifie aussi que l'APK d'origine est encore intact.
  adb install -r --no-streaming "$GALLERY_PUBLIC_APK"
  new_uid=$(adb shell pm list packages -U "$new_package" | tr -d '\r' | awk -v pkg="package:$new_package" '$1==pkg {print $2}')
  [[ "$new_uid" == uid:[0-9]* ]]
  if [[ "$old_package" == "$new_package" ]]; then
    mode=update
    [[ "$old_uid" == "$new_uid" && "$old_cert" == "$new_cert" ]]
  else
    mode=coexistence
    [[ "$old_uid" != "$new_uid" ]]
  fi
  new_path=$(adb shell pm path "$new_package" | tr -d '\r' | sed -n 's/^package://p')
  new_digest=$(adb shell sha256sum "$new_path" | cut -d ' ' -f1)
  [[ "$new_digest" == "$(sha256sum "$GALLERY_PUBLIC_APK" | cut -d ' ' -f1)" ]]
  if [[ "$mode" == coexistence ]]; then
    [[ "$old_digest" == "$(adb shell sha256sum "$old_path" | cut -d ' ' -f1)" ]]
  fi
  python3 - "$out/installation-publique.json" "$old_package" "$new_package" "$mode" "$old_digest" "$new_digest" "$old_uid" "$new_uid" "$old_cert" "$new_cert" <<'PYMETA'
from pathlib import Path
import json,sys
path,old,new,mode,before,after,old_uid,new_uid,old_cert,new_cert = sys.argv[1:]
Path(path).write_text(json.dumps(dict(old=old,new=new,mode=mode,old_sha256=before,new_sha256=after,old_uid=old_uid,new_uid=new_uid,old_signer=old_cert,new_signer=new_cert,prior_uninstalled=False),indent=2))
PYMETA
fi
adb install -r --no-streaming "$apk"
bash "$here/gallery_audio_reader/install.sh"
python3 "$here/gallery_audio_probe.py" --bench-dir "$bench" --output "$out" --apk-sha "$expected" --secondary "$case_name" --package "$package"
