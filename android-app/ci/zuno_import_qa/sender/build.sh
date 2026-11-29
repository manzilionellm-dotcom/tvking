#!/usr/bin/env bash
set -euo pipefail
src=$(realpath "$(dirname "$0")")
out=$(realpath "$1")
mkdir -p "$out/assets" "$out/classes"
cd "$out"
bt=$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)
platform=$(find "$ANDROID_HOME/platforms" -name android.jar | sort -V | tail -1)
ffmpeg -v error -f lavfi -i testsrc2=size=160x90:rate=12 -t 1 -c:v libx264 -pix_fmt yuv420p assets/Zuno-qa-recu.mp4
javac -source 8 -target 8 -classpath "$platform" -d classes "$src"/*.java
jar cf classes.jar -C classes .
"$bt/d8" --min-api 24 --lib "$platform" --output . classes.jar
"$bt/aapt" package -f -M "$src/AndroidManifest.xml" -I "$platform" -S "$src/res" -A assets -F sender.apk
"$bt/aapt" add sender.apk classes.dex
keytool -genkeypair -noprompt -alias fixture -dname 'CN=QA' -keystore fixture.p12 -storepass android -keypass android -keyalg RSA -validity 90
"$bt/zipalign" -f 4 sender.apk aligned.apk
"$bt/apksigner" sign --ks fixture.p12 --ks-pass pass:android --out signed.apk aligned.apk
adb install signed.apk
