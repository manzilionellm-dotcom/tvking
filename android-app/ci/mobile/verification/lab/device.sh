#!/usr/bin/env bash
set -euo pipefail
base=$1
candidate=$2
suite=$3
lab=$(cd "$(dirname "$0")" && pwd)
out="$GITHUB_WORKSPACE/results"
mkdir -p "$out"
packages=(ffmpeg python3-pil fonts-dejavu-core libsqlite3-dev pulseaudio pulseaudio-utils)
[[ "$suite" == *cinema* ]] && packages+=(tesseract-ocr)
absent=()
for package in "${packages[@]}"; do
  if ! dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -qx 'install ok installed'; then absent+=("$package"); fi
done
if ((${#absent[@]})); then
  sudo apt-get -qq update
  sudo apt-get -qq install -y --no-install-recommends "${absent[@]}"
fi
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"
export ANDROID_AVD_HOME="$RUNNER_TEMP/7motion-lab-avd"
mkdir -p "$ANDROID_AVD_HOME"
sudo setfacl -m "u:$(id -un):rw" /dev/kvm
image="system-images;android-35;google_apis;x86_64"
if [[ "${SEVEN_API:-35}" == 28 ]]; then image='system-images;android-28;google_apis;x86_64'; fi
if [[ "${SEVEN_API:-35}" == 25 ]]; then image='system-images;android-25;google_apis;x86_64'; fi
package_dir=${image//;/\/}
if [[ ! -x "$ANDROID_HOME/emulator/emulator" || ! -f "$ANDROID_HOME/$package_dir/system.img" ]]; then
  sdkmanager emulator "$image" >/dev/null
fi
avdmanager create avd -f -n sevenlab -k "$image" -d pixel_2 <<< no
if [[ "${SEVEN_API:-35}" == 25 ]]; then
  python3 - "$ANDROID_AVD_HOME/sevenlab.avd/config.ini" <<'PYTHON'
import sys
from pathlib import Path
p=Path(sys.argv[1]);wanted={'hw.lcd.width':'480','hw.lcd.height':'720','hw.lcd.density':'200','skin.name':'480x720','skin.dynamic':'yes','skin.path':'_no_skin','showDeviceFrame':'no'}
rows=[r for r in p.read_text().splitlines() if r.split('=',1)[0].strip() not in wanted]
p.write_text('\n'.join(rows+[f'{k}={v}' for k,v in wanted.items()])+'\n')
PYTHON
fi
if [[ "${SEVEN_API:-35}" == 35 && ( "$suite" == *zap* || "$suite" == *soak* ) ]]; then
  driver="$RUNNER_TEMP/scrcpy-v3.3.4"
  mkdir -p "$driver"
  curl -fsSL --retry 4 --retry-all-errors https://github.com/Genymobile/scrcpy/releases/download/v3.3.4/scrcpy-linux-x86_64-v3.3.4.tar.gz -o "$driver/archive.tgz"
  echo "0305d98c06178c67e12427bbf340c436d0d58c9e2a39bf9ffbbf8f54d7ef95a5  $driver/archive.tgz" | sha256sum --check
  tar -xzf "$driver/archive.tgz" --strip-components=1 -C "$driver"
  export SEVEN_SCRCPY="$driver/scrcpy"
fi
audio=(-noaudio)
if [[ "$suite" != startup-fast && "$suite" != inspection ]]; then
  pulseaudio --start --exit-idle-time=-1
  pactl load-module module-null-sink sink_name=seven_lab rate=48000 >/dev/null
  pactl set-default-sink seven_lab
  export PULSE_SINK=seven_lab QEMU_AUDIO_DRV=pa
  audio=()
fi
graphics=(-gpu swiftshader -memory 3072)
if [[ "${SEVEN_API:-35}" == 25 ]]; then
  graphics=(-gpu swangle -feature -Vulkan -feature -GLDMA -feature -GLDMA2 -feature -GLDirectMem -memory 2048)
fi
"$ANDROID_HOME/emulator/emulator" -avd sevenlab -no-window "${audio[@]}" -no-boot-anim -no-snapshot -no-metrics "${graphics[@]}" -cores 4 -partition-size 3072 >"$RUNNER_TEMP/emulator7.log" 2>&1 &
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
adb shell wm dismiss-keyguard || true
if [[ "${SEVEN_API:-35}" == 25 ]]; then
  echo "API25 smoke uses the boot-time display configuration"
else
  adb shell wm size 1080x1920
  adb shell wm density 420
fi
record_diag() {
  for attempt in 1 2 3; do
    if timeout 10 adb "$@"; then return 0; fi
    timeout 12 adb wait-for-device || true
    sleep 1
  done
  echo "Diagnostic unavailable: $*"
}
{
  record_diag shell getprop ro.build.fingerprint
  record_diag shell getprop ro.product.cpu.abilist
  record_diag shell dumpsys SurfaceFlinger | sed -n '/GLES:/p' | head -2 || true
  record_diag shell wm size
  record_diag shell wm density
  record_diag shell cat /proc/meminfo | head -5 || true
  record_diag shell dumpsys display | sed -n '/mActiveModeId/p;/mActiveRenderFrameRate/p;/refreshRate=/p' | head -6 || true
} > "$out/device.txt"
timeout 40 adb wait-for-device
# L'application ne démarre qu'une fois son UID limité à la boucle locale.
for attempt in 1 2 3; do
  if timeout 145 adb install -r "$base"; then break; fi
  if [[ "$attempt" == 3 ]]; then
    tail -n 35 "$RUNNER_TEMP/emulator7.log"
    exit 1
  fi
  timeout 30 adb wait-for-device || true
done
export PYTHONPATH="$lab"
python3 -c 'from labui import isolate_app; isolate_app()'
if [[ "${SEVEN_SEED_VIDEO:-0}" == 1 ]]; then
  cc -Os -static "$lab/seed-video.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/seed-video"
  adb push "$RUNNER_TEMP/seed-video" /data/local/tmp/seven-seed-video
  adb shell chmod 755 /data/local/tmp/seven-seed-video
  cc -Os -static "$lab/catalog-read.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/catalog-read"
  adb push "$RUNNER_TEMP/catalog-read" /data/local/tmp/seven-catalog-read
  adb shell chmod 755 /data/local/tmp/seven-catalog-read
fi
adb shell settings put secure show_ime_with_hard_keyboard 0
adb shell settings put secure immersive_mode_confirmations confirmed
bash "$lab/../driver/start.sh"
export SEVEN_ACCESSIBILITY=1
if [[ "$suite" == android-anr ]]; then
  cc -Os -static "$lab/seed_upgrade.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/seven-lab-compat"
  adb push "$RUNNER_TEMP/seven-lab-compat" /data/local/tmp/seven-lab-compat
  adb shell chmod 0755 /data/local/tmp/seven-lab-compat
  /usr/bin/python3 "$lab/anr-startup.py" "$base" "$candidate" "$out"
elif [[ "$suite" == startup-* ]]; then
  cc -Os -static "$lab/seed_upgrade.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/seven-lab-compat"
  adb push "$RUNNER_TEMP/seven-lab-compat" /data/local/tmp/seven-lab-compat
  adb shell chmod 0755 /data/local/tmp/seven-lab-compat
  mode=${suite#startup-}
  if [[ "$mode" == adverse ]]; then
    python3 "$lab/adverse-start.py" "$base" "$candidate" "$out"
  else
    python3 "$lab/startup-stable.py" "$mode" "$base" "$candidate" "$out"
  fi
elif [[ "$suite" == pair-upgrade-ab && "${SEVEN_LAB_PAIR:-0}" == 1 ]]; then
  [[ "$(adb shell getprop ro.kernel.qemu | tr -d '\r')" == 1 ]]
  adb shell cat /proc/sys/kernel/random/boot_id | tr -d '\r' > "$out/boot-id.txt"
  cc -Os -static "$lab/seed_upgrade.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/seven-lab-compat"
  adb push "$RUNNER_TEMP/seven-lab-compat" /data/local/tmp/seven-lab-compat
  adb shell chmod 0755 /data/local/tmp/seven-lab-compat
  /usr/bin/python3 "$lab/paired-upgrade.py" "$base" "$candidate" "$out"
elif [[ "$suite" == pair-* ]]; then
  kind=${suite#pair-}
  sequence=${kind##*-}
  kind=${kind%-*}
  if [[ "$kind" =~ ^zap-(portrait|landscape)$ ]]; then
    export SEVEN_ZAP_ORIENTATION="${BASH_REMATCH[1]}"
    kind=zap
  fi
  editions=(public lab)
  if [[ "${SEVEN_LAB_PAIR:-0}" == 1 ]]; then
    [[ "$(adb shell getprop ro.kernel.qemu | tr -d '\r')" == 1 ]]
    adb shell cat /proc/sys/kernel/random/boot_id | tr -d '\r' > "$out/boot-id.txt"
    editions=(before after)
    [[ "$sequence" == ba ]] && editions=(after before)
  fi
  [[ "$sequence" == ba && "${SEVEN_LAB_PAIR:-0}" != 1 ]] && editions=(lab public)
  if [[ "$kind" == scroll ]]; then
    curl -fsSL --retry 3 https://get.perfetto.dev/trace_processor -o "$RUNNER_TEMP/trace_processor"
    chmod +x "$RUNNER_TEMP/trace_processor"
    export TRACE_PROCESSOR_BIN="$RUNNER_TEMP/trace_processor"
    "$TRACE_PROCESSOR_BIN" --version
  fi
  if [[ "$kind" == catalog ]]; then
    cc -Os -static "$lab/catalog-read.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/catalog-read"
    adb push "$RUNNER_TEMP/catalog-read" /data/local/tmp/seven-catalog-read
    adb shell chmod 0755 /data/local/tmp/seven-catalog-read
  fi
  for edition in "${editions[@]}"; do
    export LAB_PACKAGE=com.manzilionellm.tvking.lab
    apk="$candidate"
    if [[ "$edition" == after && "${SEVEN_WAIT_FOR_FINAL:-0}" == 1 ]]; then
      [[ "$suite" == pair-soak-ab && "${SEVEN_LAB_PAIR:-0}" == 1 ]]
      python3 - "$out/before/media-trials.jsonl" <<'PYTHON'
import json,sys
with open(sys.argv[1]) as evidence:
    valid=any(r.get('task')=='soak-summary' and r.get('duration_s',0)>=5400 for r in map(json.loads,evidence))
if not valid:sys.exit('No complete baseline soak; ending before waiting for approval.')
PYTHON
      python3 "$lab/paired-inputs.py" "$(dirname "$candidate")" "$out" wait-approved
    fi
    if [[ "$edition" == public ]]; then
      export LAB_PACKAGE=com.manzilionellm.tvking
      apk="$base"
    fi
    if [[ "${SEVEN_LAB_PAIR:-0}" == 1 ]]; then
      [[ "$edition" == before ]] && apk="$base"
      if adb shell pm path "$LAB_PACKAGE" | grep -q '^package:'; then
        adb uninstall "$LAB_PACKAGE" | grep -Fx Success
      fi
      mkdir -p "$out/$edition"
      adb shell cat /proc/sys/kernel/random/boot_id | tr -d '\r' > "$out/$edition/boot-id.txt"
      cmp "$out/boot-id.txt" "$out/$edition/boot-id.txt"
    fi
    mkdir -p "$out/$edition"
    python3 "$lab/edition_guard.py" "$LAB_PACKAGE" "$out/$edition/edition-isolation.json"
    adb install -r "$apk"
    python3 -c 'from labui import isolate_app;isolate_app()'
    if [[ "$kind" == home && "${SEVEN_LAB_PAIR:-0}" == 1 ]]; then
      /usr/bin/python3 "$lab/paired-home.py" "$apk" "$out/$edition" "$edition" || touch "$out/$edition/incomplete"
    elif [[ "$kind" == catalog || "$kind" == cinema ]]; then
      /usr/bin/python3 "$lab/$kind-device.py" "$apk" "$out/$edition" || touch "$out/$edition/incomplete"
    else
      /usr/bin/python3 "$lab/media.py" "$apk" "$out/$edition" "$kind" || touch "$out/$edition/incomplete"
    fi
  done
  ! find "$out" -name incomplete | grep -q .
elif [[ "$suite" == cast || "$suite" == keyboard || "$suite" == rec-failures || "$suite" == vpn ]]; then
  adb install -r "$candidate"
  case "$suite" in
    keyboard) /usr/bin/python3 "$lab/keyboard-device.py" "$candidate" "$out";;
    *) /usr/bin/python3 "$lab/$suite-device.py" "$candidate" "$out";;
  esac
else
  python3 "$lab/edition_guard.py" "$LAB_PACKAGE" "$out/edition-isolation.json"
  /usr/bin/python3 "$lab/media.py" "$candidate" "$out" "$suite"
fi
