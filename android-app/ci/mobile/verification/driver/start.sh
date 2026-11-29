#!/usr/bin/env bash
# Install only on the disposable emulator alongside the unchanged app under test.
set -euo pipefail
driver=$(cd "$(dirname "$0")" && pwd)
work="$RUNNER_TEMP/seven-driver-build"
mkdir -p "$work/classes" "$work/dex"
sdkmanager 'platforms;android-35' 'build-tools;35.0.0' >/dev/null
tools="$ANDROID_HOME/build-tools/35.0.0"
api="$ANDROID_HOME/platforms/android-35/android.jar"
javac --release 8 -classpath "$api" -d "$work/classes" "$driver/UiSnapshot.java" "$driver/SurfaceControlActivity.java" "$driver/LayerCapture.java"
"$tools/d8" --min-api 24 --lib "$api" --output "$work/dex" "$work/classes/seven/motion/audit/"*.class
"$tools/aapt2" link -I "$api" --manifest "$driver/AndroidManifest.xml" -o "$work/driver-raw.apk"
(cd "$work/dex" && zip -q "$work/driver-raw.apk" classes.dex)
"$tools/zipalign" -f 4 "$work/driver-raw.apk" "$work/driver-aligned.apk"
keytool -genkeypair -keyalg RSA -alias driver -storepass ephemeral7 -keypass ephemeral7 -dname CN=Driver -validity 2 -keystore "$work/key" >/dev/null 2>&1
"$tools/apksigner" sign --ks "$work/key" --ks-pass pass:ephemeral7 --out "$work/driver.apk" "$work/driver-aligned.apk"
adb install "$work/driver.apk"
adb shell am instrument -w seven.motion.audit/.UiSnapshot >"$work/instrumentation.log" 2>&1 &
adb forward tcp:18431 localabstract:seven_motion_qa_tree >/dev/null
python3 - <<'PY'
import socket,time
from xml.etree.ElementTree import parse
for _ in range(100):
    try:
        with socket.create_connection(("127.0.0.1",18431),2) as s:
            s.sendall(b"SNAPSHOT\n")
            if parse(s.makefile("rb")).getroot().tag=="hierarchy": break
    except Exception: pass
    time.sleep(.1)
else: raise RuntimeError("accessibility driver did not start")
PY
