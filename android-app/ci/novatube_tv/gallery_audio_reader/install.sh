#!/usr/bin/env bash
# Petit lecteur indépendant sans compte, sans réseau, sans interaction avec le stockage applicatif.
set -euo pipefail
reader=$(dirname "$(realpath "$0")")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:?}}
platform="$sdk/platforms/android-35/android.jar"
export PATH="$sdk/build-tools/35.0.0:$sdk/platform-tools:$PATH"
mkdir "$work/classes" "$work/dex"
javac -source 8 -target 8 -classpath "$platform" -d "$work/classes" "$reader/Probe.java"
jar cf "$work/classes.jar" -C "$work/classes" .
d8 --min-api 24 --lib "$platform" --output "$work/dex" "$work/classes.jar"
aapt package -f -M "$reader/AndroidManifest.xml" -I "$platform" -F "$work/reader.apk"
zip -qj "$work/reader.apk" "$work/dex/classes.dex"
zipalign -f 4 "$work/reader.apk" "$work/aligned.apk"
keytool -genkeypair -alias probe -keyalg RSA -keysize 2048 -validity 2 -dname CN=GalleryAudioQA -keystore "$work/sign.p12" -storepass disposable -keypass disposable
apksigner sign --ks "$work/sign.p12" --ks-pass pass:disposable --out "$work/signed.apk" "$work/aligned.apk"
adb install -g "$work/signed.apk"
