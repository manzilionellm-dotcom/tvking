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
if [[ "${SEVEN_API:-35}" == 25 ]]; then image='system-images;android-25;google_apis;x86_64'; fi
if [[ "${SEVEN_API:-35}" == 28 ]]; then image='system-images;android-28;google_apis;x86_64'; fi
package_dir=${image//;/\/}
if [[ ! -x "$ANDROID_HOME/emulator/emulator" || ! -f "$ANDROID_HOME/$package_dir/system.img" ]]; then
  sdkmanager emulator "$image" >/dev/null
fi
avdmanager create avd -f -n sevenlab -k "$image" -d pixel_2 <<< no
audio=(-noaudio)
if [[ "$suite" == *lifecycle* ]]; then export SEVEN_RAM_MIB=1536; fi
if [[ "$suite" != startup-fast && "$suite" != inspection ]]; then
  pulseaudio --start --exit-idle-time=-1
  pactl load-module module-null-sink sink_name=seven_lab rate=48000 >/dev/null
  pactl set-default-sink seven_lab
  export PULSE_SINK=seven_lab QEMU_AUDIO_DRV=pa
  audio=()
fi
"$ANDROID_HOME/emulator/emulator" -avd sevenlab -no-window "${audio[@]}" -no-boot-anim -no-snapshot -no-metrics -gpu swiftshader -memory "${SEVEN_RAM_MIB:-3072}" -cores 4 -partition-size 3072 >"$RUNNER_TEMP/emulator7.log" 2>&1 &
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
# API 25 can restart adbd during the first settings request.
trap 'echo "Préparation interrompue à la ligne $LINENO" >&2' ERR
set_device() {
  local attempt
  for attempt in 1 2 3 4; do
    if adb shell "$@"; then return 0; fi
    timeout 20 adb wait-for-device || true
    sleep 2
  done
  echo "Option appareil non confirmée: $1 $2" >&2
}
read_android_property() {
  local name=$1 value
  for attempt in {1..8}; do
    value=$(adb shell getprop "$name" 2>/dev/null | tr -d '\r') || value=''
    if [[ -n "$value" ]]; then
      echo "$value"
      return 0
    fi
    timeout 15 adb wait-for-device || true
    sleep 2
  done
  echo "Propriété Android indisponible : $name" >&2
  return 1
}
set_device svc power stayon true
set_device settings put secure immersive_mode_confirmations confirmed
set_device input keyevent 224
adb shell wm dismiss-keyguard || true
if [[ "$suite" == pair-catalog-* || "$suite" == startup-* || "$suite" == keyboard || "$suite" == *cycles* ]]; then
  set_device wm size 720x1280
  set_device wm density 280
elif [[ "$suite" == smoke && "${SEVEN_API:-35}" == 25 ]]; then
  set_device wm size 480x720
  set_device wm density 200
else
  set_device wm size 1080x1920
  set_device wm density 420
fi
{
  read_android_property ro.build.fingerprint
  echo "boot_id=$(adb shell cat /proc/sys/kernel/random/boot_id | tr -d '\r')"
  echo "runner_job=$GITHUB_JOB; run=$GITHUB_RUN_ID; attempt=$GITHUB_RUN_ATTEMPT"
  echo "RAM_requested_MiB=${SEVEN_RAM_MIB:-3072}"
  read_android_property ro.product.cpu.abilist
  set_device wm size
  set_device wm density
  adb shell cat /proc/meminfo | head -5 || true
  adb shell dumpsys display | sed -n '/mActiveModeId/p;/mActiveRenderFrameRate/p;/refreshRate=/p' | head -6 || true
} > "$out/device.txt"
# L'application ne démarre qu'une fois son UID limité à la boucle locale.
installed=no
for attempt in {1..4}; do
  if adb shell pm path android >/dev/null && adb install -r "$base"; then
    installed=yes
    break
  fi
  timeout 20 adb wait-for-device || true
  sleep 3
done
[[ "$installed" == yes ]]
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
if [[ "$suite" == *lifecycle* ]]; then
  cc -O2 -static "$lab/ram_pressure.c" -o "$RUNNER_TEMP/seven-pressure"
  adb push "$RUNNER_TEMP/seven-pressure" /data/local/tmp/seven-pressure
  adb shell chmod 0755 /data/local/tmp/seven-pressure
fi
if [[ "$suite" == keyboard ]]; then
  set_device settings put secure show_ime_with_hard_keyboard 1
else
  set_device settings put secure show_ime_with_hard_keyboard 0
fi
set_device settings put secure immersive_mode_confirmations confirmed
bash "$lab/../driver/start.sh"
export SEVEN_ACCESSIBILITY=1
if [[ "$suite" == startup-* ]]; then
  cc -Os -static "$lab/seed_upgrade.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/seven-lab-compat"
  adb push "$RUNNER_TEMP/seven-lab-compat" /data/local/tmp/seven-lab-compat
  adb shell chmod 0755 /data/local/tmp/seven-lab-compat
  mode=${suite#startup-}
  if [[ "$mode" == adverse ]]; then
    python3 "$lab/adverse-start.py" "$base" "$candidate" "$out"
  else
    python3 "$lab/startup-stable.py" "$mode" "$base" "$candidate" "$out"
  fi
elif [[ "$suite" == pair-* || "$suite" == sources ]]; then
  kind=${suite#pair-}
  sequence=${kind##*-}
  kind=${kind%-*}
  editions=(public lab)
  if [[ "$suite" == sources ]]; then editions=(lab); fi
  [[ "$sequence" == ba ]] && editions=(lab public)
  if [[ "$kind" == scroll ]]; then
    curl -fsSL --retry 3 https://get.perfetto.dev/trace_processor -o "$RUNNER_TEMP/trace_processor"
    chmod +x "$RUNNER_TEMP/trace_processor"
    export TRACE_PROCESSOR_BIN="$RUNNER_TEMP/trace_processor"
    "$TRACE_PROCESSOR_BIN" --version
  fi
  if [[ "$kind" == sources ]]; then
    cc -Os -static "$lab/source-read.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/seven-source-read"
    adb push "$RUNNER_TEMP/seven-source-read" /data/local/tmp/seven-source-read
    adb shell chmod 0755 /data/local/tmp/seven-source-read
    ffmpeg -v error -f lavfi -i testsrc2=size=320x180:rate=16 -f lavfi -i sine=frequency=660 -t 6 -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac -f mpegts -y "$RUNNER_TEMP/seven-sources.ts"
  fi
  if [[ "$kind" == catalog ]]; then
    cc -Os -static "$lab/catalog-read.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/catalog-read"
    adb push "$RUNNER_TEMP/catalog-read" /data/local/tmp/seven-catalog-read
    adb shell chmod 0755 /data/local/tmp/seven-catalog-read
    probe="$RUNNER_TEMP/7m-transfer"
    platform="$ANDROID_HOME/platforms/android-35/android.jar"
    mkdir -p "$probe/classes"
    javac --release 8 -d "$probe/classes" "$lab/CatalogTransfer.java"
    "$ANDROID_HOME/build-tools/35.0.0/d8" --min-api 25 --lib "$platform" --output "$probe/transfer.jar" "$probe/classes/seven/motion/qa/CatalogTransfer.class"
    adb push "$probe/transfer.jar" /data/local/tmp/seven-transfer.jar
    adb shell 'CLASSPATH=/data/local/tmp/seven-transfer.jar app_process / seven.motion.qa.CatalogTransfer' > "$out/catalog-android-transfer.jsonl" 2>"$RUNNER_TEMP/catalog-transfer-errors.txt" &
    for attempt in {1..30}; do
      if grep -qm1 '"ready":true' "$out/catalog-android-transfer.jsonl"; then
        export SEVEN_CATALOG_METRICS="$out/catalog-android-transfer.jsonl"
        break
      fi
      sleep .3
    done
  fi
  for edition in "${editions[@]}"; do
    export LAB_PACKAGE=com.manzilionellm.tvking.lab
    apk="$candidate"
    if [[ "$edition" == public ]]; then
      export LAB_PACKAGE=com.manzilionellm.tvking
      apk="$base"
    fi
    mkdir -p "$out/$edition"
    if [[ "$edition" == public ]]; then other=com.manzilionellm.tvking.lab; else other=com.manzilionellm.tvking; fi
    if adb shell pm path "$other" | grep -q '^package:'; then adb shell am force-stop "$other"; fi
    if adb shell pidof "$other" | grep -Eq '[0-9]'; then exit 8; fi
    echo "$other absent de la table des processus avant installation" > "$out/$edition/isolation.txt"
    adb install -r "$apk"
    python3 -c 'from labui import isolate_app;isolate_app()'
    if [[ "$kind" == catalog || "$kind" == cinema || "$kind" == sources ]]; then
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
  /usr/bin/python3 "$lab/media.py" "$candidate" "$out" "$suite"
fi
