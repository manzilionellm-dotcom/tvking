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
/usr/bin/python3 "$lab/one_install.py" init || exit 1
/usr/bin/python3 "$lab/one_install.py" before-media || exit 1
/usr/bin/python3 "$lab/media.py" "$apk" "$out" rec
exit "$?"
