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
# Uniquement une activité de mire, sans permission ni accès réseau. Son tampon contient l'URL de test.
clip="$work/clip"
mkdir -p "$clip/classes" "$clip/dex"
cat > "$clip/AndroidManifest.xml" <<'XML'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="test.qa.fixtureclip">
  <uses-sdk android:minSdkVersion="24" android:targetSdkVersion="35"/>
  <application android:label="Local test clipboard" android:theme="@android:style/Theme.Material.NoActionBar">
    <activity android:name=".Copy" android:exported="true"/>
  </application>
</manifest>
XML
cat > "$clip/Copy.java" <<'JAVA'
package test.qa.fixtureclip;
import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
public class Copy extends Activity {
    private boolean sent = false;
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (!hasFocus || sent) return;
        sent = true;
        getSystemService(ClipboardManager.class).setPrimaryClip(
            ClipData.newPlainText("Local test fixture", "http://127.0.0.1:18471/channels.m3u"));
        getWindow().getDecorView().postDelayed(this::finish, 600);
    }
}
JAVA
platform="$sdk/platforms/android-35/android.jar"
javac -source 8 -target 8 -classpath "$platform" -d "$clip/classes" "$clip/Copy.java"
jar cf "$clip/code.jar" -C "$clip/classes" .
d8 --min-api 24 --lib "$platform" --output "$clip/dex" "$clip/code.jar"
aapt package -f -M "$clip/AndroidManifest.xml" -I "$platform" -F "$clip/unsigned.apk"
zip -qj "$clip/unsigned.apk" "$clip/dex/classes.dex"
zipalign -f 4 "$clip/unsigned.apk" "$clip/aligned.apk"
keytool -genkeypair -alias fixture -keyalg RSA -keysize 2048 -validity 2 -dname CN=Fixture -keystore "$clip/signing.p12" -storepass disposable -keypass disposable
apksigner sign --ks "$clip/signing.p12" --ks-pass pass:disposable --out "$clip/clipboard.apk" "$clip/aligned.apk"
adb install "$clip/clipboard.apk"
python3 "$here/tivimate_fixture.py" "$out" --bootstrap --tivimate-apk "$TIVIMATE_APK" --nova-apk "$apk"
adb reverse tcp:8788 tcp:8788
python3 "$here/tivimate_fixture.py" "$out" --consent-tivimate-533 --player TiviMate
if python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("opening") else 1)' "$out/tivimate-fixture/results.json"; then
  python3 "$here/tivimate_fixture.py" "$out" --player NOVATUBE
fi

