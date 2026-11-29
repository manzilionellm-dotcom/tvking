#!/usr/bin/env bash
set -euo pipefail
lab=$(dirname "$0")
build="$RUNNER_TEMP/seven-tone-control"
mkdir -p "$build/src/seven/motion/labtone" "$build/classes" "$build/dex"
sdkmanager 'platforms;android-35' 'build-tools;35.0.0' >/dev/null
a="$ANDROID_HOME/platforms/android-35/android.jar"
b="$ANDROID_HOME/build-tools/35.0.0"
cp "$lab/ToneActivity.java" "$build/src/seven/motion/labtone/"
javac --release 8 -classpath "$a" -d "$build/classes" "$build/src/seven/motion/labtone/ToneActivity.java"
"$b/d8" --min-api 24 --lib "$a" --output "$build/dex" "$build/classes/seven/motion/labtone/ToneActivity.class"
"$b/aapt2" link -I "$a" --manifest "$lab/ToneManifest.xml" -o "$build/raw.apk"
(cd "$build/dex" && zip -q "$build/raw.apk" classes.dex)
"$b/zipalign" -f 4 "$build/raw.apk" "$build/aligned.apk"
keytool -genkeypair -keyalg RSA -alias tone -storepass ephemeral7 -keypass ephemeral7 -dname CN=LocalAudioCalibration -validity 2 -keystore "$build/key" >/dev/null 2>&1
"$b/apksigner" sign --ks "$build/key" --ks-pass pass:ephemeral7 --out "$build/control.apk" "$build/aligned.apk"
adb install "$build/control.apk"
