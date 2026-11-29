#!/usr/bin/env bash
set -euo pipefail
base=$(cd "$(dirname "$0")" && pwd)
work="$RUNNER_TEMP/seven-fixture-input"
mkdir -p "$work/classes" "$work/dex" "$work/res/xml"
platform="$ANDROID_HOME/platforms/android-35/android.jar"
tools="$ANDROID_HOME/build-tools/35.0.0"
cat > "$work/AndroidManifest.xml" <<'XML'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="seven.motion.labcontact"><uses-sdk android:minSdkVersion="24" android:targetSdkVersion="28"/><application android:label="Contrôle LAB"><activity android:name=".Compare" android:exported="true"/></application></manifest>
XML
javac --release 8 -classpath "$platform" -d "$work/classes" "$base/Compare.java"
"$tools/d8" --min-api 24 --lib "$platform" --output "$work/dex" "$work"/classes/seven/motion/labcontact/*.class

"$tools/aapt2" link -I "$platform" --manifest "$work/AndroidManifest.xml" -o "$work/raw.apk"
(cd "$work/dex" && zip -q "$work/raw.apk" classes.dex)
"$tools/zipalign" -f 4 "$work/raw.apk" "$work/aligned.apk"
keytool -genkeypair -keyalg RSA -alias ime -storepass ephemeral7 -keypass ephemeral7 -dname CN=FixtureInput -validity 2 -keystore "$work/key" >/dev/null 2>&1
"$tools/apksigner" sign --ks "$work/key" --ks-pass pass:ephemeral7 --out "$work/ime.apk" "$work/aligned.apk"
adb install "$work/ime.apk"
