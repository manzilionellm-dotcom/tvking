#!/usr/bin/env bash
set -euo pipefail
base=$1
candidate=$2
suite=$3
lab=$(cd "$(dirname "$0")" && pwd)
out="$GITHUB_WORKSPACE/results"
mkdir -p "$out"
sudo apt-get -qq update
sudo apt-get -qq install -y ffmpeg python3-pil fonts-dejavu-core
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"
export ANDROID_AVD_HOME="$RUNNER_TEMP/7motion-lab-avd"
mkdir -p "$ANDROID_AVD_HOME"
sudo setfacl -m "u:$(id -un):rw" /dev/kvm
image='system-images;android-35;google_apis;x86_64'
sdkmanager emulator "$image" >/dev/null
avdmanager create avd -f -n sevenlab -k "$image" -d pixel_2 <<< no
"$ANDROID_HOME/emulator/emulator" -avd sevenlab -no-window -noaudio -no-boot-anim -no-snapshot -no-metrics -gpu swiftshader -memory 2048 -cores 2 -partition-size 3072 >"$RUNNER_TEMP/emulator7.log" 2>&1 &
trap 'adb emu kill >/dev/null 2>&1 || true' EXIT
timeout 150 adb wait-for-device
for ((i=0; i<100; i++)); do [[ "$(adb shell getprop sys.boot_completed | tr -d '\r')" == 1 ]] && break; sleep 3; done
[[ "$(adb shell getprop sys.boot_completed | tr -d '\r')" == 1 ]]
adb root
adb wait-for-device
[[ "$(adb shell id -u | tr -d '\r')" == 0 ]]
adb shell svc power stayon true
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
case "$suite" in
  startup) python3 "$lab/startup.py" "$base" "$candidate" "$out";;
  media-before|media-after)
    apk="$base"
    [[ "$suite" == media-after ]] && apk="$candidate"
    /usr/bin/python3 "$lab/media.py" "$apk" "$out";;
  *) exit 2;;
esac
