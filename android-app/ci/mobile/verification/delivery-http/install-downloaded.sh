#!/usr/bin/env bash
set -euo pipefail
apk=$1
out=$2
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "$RUNNER_TEMP/seven-delivery-XXXXXXXX")
port=18972
size=217590064
expect="$SEVEN_CANDIDATE_SHA256"
file=/data/local/tmp/seven-official-download.apk
jar=/data/local/tmp/seven-delivery-receiver.jar
test "$(adb shell getprop ro.kernel.qemu | tr -d '\r')" = 1
test "$(adb shell getprop ro.build.version.sdk | tr -d '\r')" = 35
if adb shell pm path "$LAB_PACKAGE" | tr -d '\r' | grep -q '^package:'; then
  echo 'The LAB package already exists in this disposable guest'; exit 1
fi
test "$(stat -c %s "$apk")" = "$size"
mkdir -p "$tmp/classes"
javac --release 8 -d "$tmp/classes" "$here/ReceiveApk.java"
sdk="$ANDROID_HOME/build-tools/35.0.0"
"$sdk/d8" --min-api 24 --lib "$ANDROID_HOME/platforms/android-35/android.jar" --output "$tmp/receiver.jar" "$tmp/classes/qa/seven/delivery/ReceiveApk.class"
test -s "$tmp/receiver.jar"
adb push "$tmp/receiver.jar" "$jar" >/dev/null
# Android 14+ requires newly loaded dex/jars to be read-only.
adb shell chmod 444 "$jar"
python3 "$here/relay.py" "$apk" "$tmp/ready" "$tmp/served.json" "$port" &
server=$!
cleanup() {
  adb reverse --remove "tcp:$port" >/dev/null 2>&1 || true
  kill "$server" >/dev/null 2>&1 || true
  wait "$server" >/dev/null 2>&1 || true
  adb shell rm -f "$jar" "$file" "$file.part" >/dev/null 2>&1 || true
}
trap cleanup EXIT
for n in {1..80}; do [[ -f "$tmp/ready" ]] && break; sleep .1; done
test -f "$tmp/ready"
adb reverse "tcp:$port" "tcp:$port" >/dev/null
adb shell "CLASSPATH='$jar' app_process / qa.seven.delivery.ReceiveApk 'http://127.0.0.1:$port/candidate.apk' '$file' '$size' '$expect'" | tr -d '\r' > "$out/android-http-identity.json"
jq -e --arg sha "$expect" --argjson size "$size" '.http_status==200 and .bytes==$size and .guest_receive_sha256==$sha' "$out/android-http-identity.json" >/dev/null
# Independently hash the closed file with Android's own utility before passing that exact file to PackageManager.
guest_file_sha=$(adb shell toybox sha256sum "$file" | awk '{print $1}')
test "$guest_file_sha" = "$expect"
cp "$tmp/served.json" "$out/http-relay-receipt.json"
jq -e --argjson size "$size" '.status==200 and .bytes_served==$size' "$out/http-relay-receipt.json" >/dev/null
adb shell chmod 644 "$file"
reply=$(adb shell pm install "$file" | tr -d '\r')
if [[ "$reply" != *Success* ]]; then echo 'Guest PackageManager did not confirm installation'; exit 1; fi
installed_path=$(adb shell pm path "$LAB_PACKAGE" | tr -d '\r' | sed -n 's/^package://p')
[[ "$installed_path" == /data/app/*/base.apk && "$installed_path" != *$'\n'* ]]
guest_installed_sha=$(adb shell toybox sha256sum "$installed_path" | awk '{print $1}')
test "$guest_installed_sha" = "$expect"
jq -n --arg file_sha "$guest_file_sha" --arg installed "$guest_installed_sha" --arg archive "$OFFICIAL_ARTIFACT_SHA" \
   '{android_api:35,fresh_install:true,android_http_download:true,android_pm_install_from_received_file:true,artifact_id:15313949149,build_run:46271280767,source:"official authenticated GitHub artifact",archive_sha256:$archive,closed_file_sha256:$file_sha,installed_base_sha256:$installed}' > "$out/android-delivery-install.json"
