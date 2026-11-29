#!/usr/bin/env bash
set -u
apk=$1
out=$2
lab=$(cd "$(dirname "$0")" && pwd)
device_pkg=com.manzilionellm.tvking.lab
db="/data/user/0/$device_pkg/app_flutter/tv_king.db"
record_phase(){ echo "$1 $2" >> "$out/phase-exit.txt"; }
for name in rec-rows mutate_fixture; do
  cc -static -Os "$lab/$name.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/seven-$name" &&
    adb push "$RUNNER_TEMP/seven-$name" "/data/local/tmp/seven-$name" &&
    adb shell chmod 755 "/data/local/tmp/seven-$name" || exit 1
done
adb install -g "$RUNNER_TEMP/fossify-gallery.apk" || exit 1
adb shell pm grant "$device_pkg" android.permission.POST_NOTIFICATIONS
/usr/bin/python3 "$lab/recover_external.py" "$out" &
platform_guard=$!
trap 'kill "$platform_guard" 2>/dev/null || true' EXIT
/usr/bin/python3 "$lab/one_install.py" init || exit 1
/usr/bin/python3 "$lab/local_ts.py"
record_phase local-ts "$?"
/usr/bin/python3 "$lab/one_install.py" before-media || exit 1
/usr/bin/python3 "$lab/media.py" "$apk" "$out" rec
record_phase media "$?"
adb root; timeout 60 adb wait-for-device
/usr/bin/python3 -c 'from labui import isolate_app; isolate_app()' || exit 1
/usr/bin/python3 "$lab/one_install.py" after-media || exit 1
adb shell am force-stop "$device_pkg"
if ! adb shell /data/local/tmp/seven-mutate_fixture "$db"; then
  adb shell /data/local/tmp/seven-seed-video "$db" 2
  adb shell /data/local/tmp/seven-mutate_fixture "$db"
  record_phase fixture "$?"
fi
db_uid=$(adb shell stat -c %u "$db" | tr -d '\r')
[[ "$db_uid" =~ ^[0-9]+$ && "$db_uid" -ge 10000 ]] || exit 1
adb shell "chown $db_uid:$db_uid $db*"
cp "$RUNNER_TEMP/seven-current-driver.java" "$lab/../driver/UiSnapshot.java"
bash "$lab/../driver/start.sh" || exit 1
/usr/bin/python3 "$lab/one_install.py" before-cast || exit 1
/usr/bin/python3 "$lab/vpn-device.py" "$apk" "$out"
record_phase cast "$?"
/usr/bin/python3 "$lab/one_install.py" after-cast || exit 1
/usr/bin/python3 "$lab/check_one.py" "$out"
