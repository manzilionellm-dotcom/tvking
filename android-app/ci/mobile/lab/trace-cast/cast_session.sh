#!/usr/bin/env bash
set -euo pipefail
apk=$1
out=$2
lab=$(cd "$(dirname "$0")" && pwd)
db="/data/user/0/$LAB_PACKAGE/app_flutter/tv_king.db"
[[ "$LAB_PACKAGE" == com.manzilionellm.tvking.lab ]]
adb shell pm grant "$LAB_PACKAGE" android.permission.POST_NOTIFICATIONS
cc -static -Os "$lab/mutate_fixture.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/seven-mutate_fixture"
adb push "$RUNNER_TEMP/seven-mutate_fixture" /data/local/tmp/seven-mutate_fixture
adb shell chmod 0755 /data/local/tmp/seven-mutate_fixture
/usr/bin/python3 -c 'from labui import launch; from ui_state import wait_for_schema; import sys; launch(); wait_for_schema(sys.argv[1])' "$db"
adb shell am force-stop "$LAB_PACKAGE"
adb shell /data/local/tmp/seven-seed-video "$db" 2
adb shell /data/local/tmp/seven-mutate_fixture "$db" ts
db_uid=$(adb shell stat -c %u "$db" | tr -d '\r')
[[ "$db_uid" =~ ^[0-9]+$ && "$db_uid" -ge 10000 ]]
adb shell "chown $db_uid:$db_uid $db*"
rows=$(adb shell /data/local/tmp/seven-catalog-read "$db" | tr -d '\r')
[[ "$rows" == '2,2' ]]
echo 'controlled live rows 2' > "$out/fixture-cast.txt"
rc=0
/usr/bin/python3 "$lab/vpn-device.py" "$apk" "$out" || rc=$?
echo "cast $rc" > "$out/phase-exit.txt"
exit "$rc"
