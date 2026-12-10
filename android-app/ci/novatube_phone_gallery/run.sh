#!/usr/bin/env bash
# Contrôle sur un Pixel virtuel vierge. Le client de sélection ne reçoit aucun accès global.
set -euo pipefail
apk=$(realpath "${1:?APK Atlas local manquant}")
out=$(mkdir -p "${2:?Dossier de preuves manquant}" && realpath "$2")
expected=${3:?Empreinte de l’APK absente}
fixture=${4:?Format du flux de test absent}
version=${GALLERY_VERSION:?Version du build attendue}
code=${GALLERY_VERSION_CODE:?Code du build attendu}
here=$(dirname "$(realpath "$0")")
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK manquant}}
work=$(mktemp -d)
image='system-images;android-34;google_apis;x86_64'
serial=emulator-5554
export ANDROID_SERIAL="$serial" ANDROID_AVD_HOME="$work/avds"
export PATH="$sdk/platform-tools:$sdk/emulator:$sdk/build-tools/35.0.0:$PATH"
mkdir -p "$ANDROID_AVD_HOME"
pid=''
cleanup() {
  if [[ -n "$pid" ]]; then
    adb logcat -d -v brief AndroidRuntime:E MediaProvider:W GalleryExporter:V PlaybackRecordingTap:V CCodec:W Codec2Client:W ExoPlayerImplInternal:W '*:S' > "$out/diag-android.txt" || true
    adb emu kill >/dev/null 2>&1 || true
    kill "$pid" 2>/dev/null || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT
echo "$expected  $apk" | sha256sum -c -
sdkmanager emulator platform-tools 'platforms;android-35' 'build-tools;35.0.0' "$image"
apksigner verify --print-certs "$apk" > "$out/apk-signature.txt"
aapt dump badging "$apk" > "$out/apk-badging.txt"
grep -q "^package: name='com.sevenmotion.novatube.tv' versionCode='$code' versionName='$version'" "$out/apk-badging.txt"
printf 'no\n' | avdmanager create avd --force --name nova-gallery --package "$image" --device pixel_2
emulator -avd nova-gallery -port 5554 -no-window -no-snapshot -no-boot-anim -no-audio -no-metrics \
  -gpu swiftshader -accel on -memory 3072 -cores 4 -camera-front none -camera-back none > "$out/emulator.log" 2>&1 &
pid=$!
for ((i=0;i<180;i++)); do
  kill -0 "$pid"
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
adb shell settings put secure show_ime_with_hard_keyboard 1
adb shell wm size 1080x1920
adb shell wm density 320
adb shell svc power stayon true
adb shell input keyevent KEYCODE_WAKEUP
adb shell wm dismiss-keyguard
adb shell pm list features > "$out/features.txt"
adb reverse tcp:18471 tcp:18471
adb reverse tcp:8788 tcp:8788
adb install --no-streaming "$apk"
bash "$here/../novatube_tv/gallery_audio_reader/install.sh"
adb shell pm revoke test.qa.galleryaudio android.permission.READ_MEDIA_VIDEO
# Les deux clients réutilisent la même petite chaîne de compilation Java/Android du banc.
mkdir "$work/selector"
cp "$here/selector/"{Probe.java,AndroidManifest.xml} "$here/../novatube_tv/gallery_audio_reader/install.sh" "$work/selector/"
bash "$work/selector/install.sh"
python3 "$here/check_phone.py" --serial "$serial" --sha256 "$expected" --out "$out" --fixture "$fixture"
