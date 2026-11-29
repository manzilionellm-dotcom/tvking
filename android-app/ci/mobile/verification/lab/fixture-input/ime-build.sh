#!/usr/bin/env bash
set -euo pipefail
base=$(cd "$(dirname "$0")" && pwd)
work="$RUNNER_TEMP/seven-fixture-input"
mkdir -p "$work/classes" "$work/dex" "$work/res/xml"
platform="$ANDROID_HOME/platforms/android-35/android.jar"
tools="$ANDROID_HOME/build-tools/35.0.0"
cat > "$work/AndroidManifest.xml" <<'XML'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="seven.motion.fixtureinput">
  <uses-sdk android:minSdkVersion="24" android:targetSdkVersion="28"/>
  <application android:label="7 MOTION – clavier de test">
    <service android:name=".FixtureInput" android:exported="true" android:permission="android.permission.BIND_INPUT_METHOD">
      <intent-filter><action android:name="android.view.InputMethod"/></intent-filter>
      <meta-data android:name="android.view.im" android:resource="@xml/method"/>
    </service>
  </application>
</manifest>
XML
echo '<input-method xmlns:android="http://schemas.android.com/apk/res/android" />' > "$work/res/xml/method.xml"
javac --release 8 -classpath "$platform" -d "$work/classes" "$base/FixtureInput.java"
"$tools/d8" --min-api 24 --lib "$platform" --output "$work/dex" "$work"/classes/seven/motion/fixtureinput/*.class
"$tools/aapt2" compile --dir "$work/res" -o "$work/res.zip"
"$tools/aapt2" link -I "$platform" --manifest "$work/AndroidManifest.xml" -o "$work/raw.apk" "$work/res.zip"
(cd "$work/dex" && zip -q "$work/raw.apk" classes.dex)
"$tools/zipalign" -f 4 "$work/raw.apk" "$work/aligned.apk"
keytool -genkeypair -keyalg RSA -alias ime -storepass ephemeral7 -keypass ephemeral7 -dname CN=FixtureInput -validity 2 -keystore "$work/key" >/dev/null 2>&1
"$tools/apksigner" sign --ks "$work/key" --ks-pass pass:ephemeral7 --out "$work/ime.apk" "$work/aligned.apk"
adb install "$work/ime.apk"
previous=$(adb shell settings get secure default_input_method | tr -d '\r')
component=
for attempt in {1..15}; do
  component=$(adb shell ime list -a -s | tr -d '\r' | awk '/^seven\.motion\.fixtureinput\//{print; exit}')
  if [[ -n "$component" ]]; then break; fi
  sleep 1
done
[[ "$component" == seven.motion.fixtureinput/* ]]
adb shell ime enable "$component"
adb shell ime set "$component"
[[ "$(adb shell settings get secure default_input_method | tr -d '\r')" == "$component" ]]
if [[ "$previous" == "$component" ]]; then echo 'Le clavier de test était déjà actif'; fi
adb shell settings put secure show_ime_with_hard_keyboard 1
