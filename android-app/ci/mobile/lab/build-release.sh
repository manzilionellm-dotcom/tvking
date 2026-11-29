#!/usr/bin/env bash
set -euo pipefail
variant=${1:?baseline ou candidate}
phone=$(realpath "${2:?arbre téléphone}")
recipe_root=$(realpath "${3:?recette de construction}")
recipe="$recipe_root/android-app/ci/mobile"
runner_scripts="$GITHUB_WORKSPACE/candidate-recipe/android-app/ci/mobile/lab"
delivered="$GITHUB_WORKSPACE/delivered"
case "$variant" in
    baseline) expected_sha=$BASE_RECIPE; version=0.4.11-lab; version_code=1795900017 ;;
    candidate) expected_sha=$GITHUB_SHA; version=0.4.19-lab; version_code=1795900025 ;;
    *) exit 2 ;;
esac
test "$(git -C "$recipe_root" rev-parse HEAD)" = "$expected_sha"
cd "$phone"
bash "$recipe/free/assemble-qa-sources.sh" "$recipe" "$GITHUB_WORKSPACE/production-source"
python3 "$recipe/free/prepare_qa_android.py" --mode release --swipe
python3 - <<'PY'
from pathlib import Path
def replace_exact(name, original, replacement):
    path = Path(name)
    src = path.read_text()
    if src.count(original) != 1:
        raise SystemExit(f"Unexpected LAB input in {name}: {original}")
    path.write_text(src.replace(original, replacement))
replace_exact('android/app/build.gradle.kts', 'applicationIdSuffix = ".qa.swipe"', 'applicationIdSuffix = ".lab"')
replace_exact('android/app/src/main/AndroidManifest.xml', 'android:label="7 MOTION Test 0.4.4"', 'android:label="7 MOTION LAB"')
PY

if [[ "$variant" == candidate ]]; then
    git apply --check "$recipe/free/lab-cinema-dlna-handoff.patch"
    git apply "$recipe/free/lab-cinema-dlna-handoff.patch"
    git apply --check "$recipe/free/lab-fullscreen-player-route.patch"
    git apply "$recipe/free/lab-fullscreen-player-route.patch"
    git apply --check "$recipe/free/lab-rendered-frame-event.patch"
    git apply "$recipe/free/lab-rendered-frame-event.patch"
    git apply --check "$recipe/free/lab-cast-phone-play.patch"
    git apply "$recipe/free/lab-cast-phone-play.patch"
    git apply --check "$recipe/free/lab-cast-resume-remote-channel.patch"
    git apply "$recipe/free/lab-cast-resume-remote-channel.patch"
    git apply --check "$recipe/free/lab-native-first-picture-timeout.patch"
    git apply "$recipe/free/lab-native-first-picture-timeout.patch"
    git apply --check "$recipe/free/lab-cast-stop-during-player-zap.patch"
    git apply "$recipe/free/lab-cast-stop-during-player-zap.patch"
    python3 "$recipe/free/test-cast-phone-play.py" "$phone"
    python3 "$recipe/free/test-cast-phone-play.py" "$phone" --full-panel
    python3 "$recipe/free/test-cast-phone-play.py" "$phone" --first-picture

    flutter test --no-pub --reporter expanded --dart-define=PLAY_BUILD=true test/features/cast/session_lifecycle_test.dart
    bash "$recipe/free/test-release.sh"
fi
flutter build apk --release --no-pub --no-tree-shake-icons \
    --target-platform=android-arm,android-arm64,android-x64 --obfuscate --split-debug-info=build/lab-symbols \
    --build-name="$version" --build-number="$version_code" \
    --dart-define=APP_BUILD_TS="$version_code" --dart-define=APP_BUILD_LABEL="$version" \
    --dart-define=GIT_SHA="$expected_sha" --dart-define=PLAY_BUILD=true --target=lib/main.dart
apk="$delivered/$variant.apk"
cp build/app/outputs/flutter-apk/app-release.apk "$apk"
tools=$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)
"$tools/aapt2" dump badging "$apk" > "$delivered/$variant-badging.txt"
grep -F "package: name='com.manzilionellm.tvking.lab' versionCode='$version_code' versionName='$version'" "$delivered/$variant-badging.txt"
grep -Fx "application-label:'7 MOTION LAB'" "$delivered/$variant-badging.txt"
if grep -Fxq 'application-debuggable' "$delivered/$variant-badging.txt"; then exit 1; fi
"$tools/apksigner" verify --verbose --print-certs "$apk" > "$delivered/$variant-signature.txt"
"$tools/apksigner" verify --print-certs-pem "$apk" |
    openssl x509 -outform DER -out "$delivered/$variant-cert.der"
keytool -exportcert -alias androiddebugkey -keystore "$RUNNER_TEMP/7motion-qa.jks" \
    -storepass android -file "$RUNNER_TEMP/current-lab-cert.der"
cmp "$RUNNER_TEMP/current-lab-cert.der" "$delivered/$variant-cert.der"
if [[ "$variant" == candidate ]]; then
    python3 "$runner_scripts/verify-preload.py" "$apk" > "$delivered/$variant-preload-abi.json"
fi
bash "$recipe/verify_work_database.sh" "$apk" --if-present
python3 "$recipe/free/verify_qa_ads.py" "$apk" "$tools/aapt2"
python3 "$runner_scripts/verify-native.py" "$apk" "$recipe/novatube_video/production-native-sha256.json" \
    > "$delivered/$variant-native.json"
printf 'recipe=%s\nphone=%s\nplayRecipe=%s\n' "$expected_sha" "$PHONE_BASE" "$PLAY_SOURCE" > "$delivered/$variant-source.txt"
# Generated intermediates from a previous compilation can exhaust a hosted runner.
if [[ "$variant" == baseline ]]; then flutter clean; fi
