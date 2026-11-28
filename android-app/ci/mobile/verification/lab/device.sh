#!/usr/bin/env bash
set -euo pipefail
base=$1
candidate=$2
suite=$3
lab=$(cd "$(dirname "$0")" && pwd)
out="$GITHUB_WORKSPACE/results"
mkdir -p "$out"
sudo apt-get -qq update
sudo apt-get -qq install -y ffmpeg tesseract-ocr python3-pil fonts-dejavu-core libsqlite3-dev pulseaudio pulseaudio-utils
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"
export ANDROID_AVD_HOME="$RUNNER_TEMP/7motion-lab-avd"
mkdir -p "$ANDROID_AVD_HOME"
sudo setfacl -m "u:$(id -un):rw" /dev/kvm
image='system-images;android-35;google_apis;x86_64'
sdkmanager emulator "$image" >/dev/null
avdmanager create avd -f -n sevenlab -k "$image" -d pixel_2 <<< no
audio=(-noaudio)
if [[ "$suite" != startup-fast && "$suite" != inspection ]]; then
  pulseaudio --start --exit-idle-time=-1
  pactl load-module module-null-sink sink_name=seven_lab rate=48000 >/dev/null
  pactl set-default-sink seven_lab
  export PULSE_SINK=seven_lab QEMU_AUDIO_DRV=pa
  audio=()
fi
"$ANDROID_HOME/emulator/emulator" -avd sevenlab -no-window "${audio[@]}" -no-boot-anim -no-snapshot -no-metrics -gpu swiftshader -memory 3072 -cores 4 -partition-size 3072 >"$RUNNER_TEMP/emulator7.log" 2>&1 &
trap 'adb emu kill >/dev/null 2>&1 || true' EXIT
timeout 150 adb wait-for-device
for ((i=0; i<100; i++)); do [[ "$(adb shell getprop sys.boot_completed | tr -d '\r')" == 1 ]] && break; sleep 3; done
[[ "$(adb shell getprop sys.boot_completed | tr -d '\r')" == 1 ]]
for attempt in {1..8}; do
  if [[ "$(adb shell id -u 2>/dev/null | tr -d '\r')" == 0 ]]; then break; fi
  adb root || true
  timeout 25 adb wait-for-device || true
  sleep 2
done
[[ "$(adb shell id -u | tr -d '\r')" == 0 ]]
adb shell svc power stayon true
adb shell settings put secure immersive_mode_confirmations confirmed
adb shell input keyevent 224
adb shell wm dismiss-keyguard
adb shell wm size 1080x1920
adb shell wm density 420
{
  adb shell getprop ro.build.fingerprint
  adb shell getprop ro.product.cpu.abilist
  adb shell wm size
  adb shell wm density
  adb shell cat /proc/meminfo | head -5 || true
  adb shell dumpsys display | sed -n '/mActiveModeId/p;/mActiveRenderFrameRate/p;/refreshRate=/p' | head -6 || true
} > "$out/device.txt"
# L'application ne démarre qu'une fois son UID limité à la boucle locale.
adb install "$base"
export PYTHONPATH="$lab"
python3 -c 'from labui import isolate_app; isolate_app()'
if [[ "${SEVEN_SEED_VIDEO:-0}" == 1 ]]; then
  cc -Os -static "$lab/seed-video.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/seed-video"
  adb push "$RUNNER_TEMP/seed-video" /data/local/tmp/seven-seed-video
  adb shell chmod 755 /data/local/tmp/seven-seed-video
fi
adb shell settings put secure show_ime_with_hard_keyboard 0
bash "$lab/../driver/start.sh"
export SEVEN_ACCESSIBILITY=1
if [[ "$suite" == "startup-fast" ]]; then
  cc -Os -static "$lab/seed_upgrade.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/seven-lab-compat"
  adb push "$RUNNER_TEMP/seven-lab-compat" /data/local/tmp/seven-lab-compat
  adb shell chmod 0755 /data/local/tmp/seven-lab-compat
  python3 "$lab/startup.py" "$base" "$candidate" "$out"
elif [[ "$suite" == "cast" ]]; then
  /usr/bin/python3 "$lab/cast-device.py" "$candidate" "$out"
elif [[ "$suite" == "catalog" ]]; then
  cc -O2 -static "$lab/catalog-read.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/seven-catalog-read"
  adb push "$RUNNER_TEMP/seven-catalog-read" /data/local/tmp/seven-catalog-read
  adb shell chmod 755 /data/local/tmp/seven-catalog-read
  /usr/bin/python3 "$lab/catalog-device.py" "$candidate" "$out"
elif [[ "$suite" == "cinema" || "$suite" == "rec-failures" || "$suite" == "vpn" ]]; then
  /usr/bin/python3 "$lab/$suite-device.py" "$candidate" "$out"
elif [[ "$suite" == "keyboard" ]]; then
  /usr/bin/python3 "$lab/keyboard-device.py" "$candidate" "$out"
elif [[ "$suite" == "inspection" ]]; then
  /usr/bin/python3 "$lab/inspection.py" "$candidate" "$out"
else
  /usr/bin/python3 "$lab/media.py" "$candidate" "$out" "$suite"
fi
