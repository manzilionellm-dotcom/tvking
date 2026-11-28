#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
sdk=${ANDROID_HOME:?}
tools="$sdk/build-tools/35.0.0"
api="$sdk/platforms/android-35/android.jar"
mkdir -p "$work/classes" "$work/dex"
javac --release 8 -classpath "$api" -d "$work/classes" "$here/"*.java
mapfile -t classes < <(find "$work/classes" -name '*.class')
"$tools/d8" --min-api 26 --lib "$api" --output "$work/dex" "${classes[@]}"
"$tools/aapt2" link -I "$api" --manifest "$here/AndroidManifest.xml" -o "$work/raw.apk"
(cd "$work/dex" && zip -q "$work/raw.apk" classes.dex)
"$tools/zipalign" -f 4 "$work/raw.apk" "$work/aligned.apk"
keytool -genkeypair -keyalg RSA -alias vpnlab -storepass ephemeral7 -keypass ephemeral7 -dname CN=LAB -validity 2 -keystore "$work/key" >/dev/null 2>&1
"$tools/apksigner" sign --ks "$work/key" --ks-pass pass:ephemeral7 --out "$1" "$work/aligned.apk"
