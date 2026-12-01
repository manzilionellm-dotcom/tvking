#!/usr/bin/env bash
# Régression ciblée : le vrai NativeVideoView doit attendre la surface d'un
# film, y compris au-delà du timeout. Aucun fichier signé ni déploiement.
set -euo pipefail

vod_repo="$(git rev-parse --show-toplevel)"
vod_out="$vod_repo/artifacts/vod-surface"
vod_host="$vod_repo/artifacts/vod-host"
vod_sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK Android absent}}"
vod_serial=emulator-5554
vod_avd=zuno_vod_surface_35
vod_image='system-images;android-35;google_apis;x86_64'
vod_native_path=android-app/packages/native_video_player/android/src/main/kotlin/com/manzilionellm/native_video_player/NativeVideoView.kt
vod_native="$vod_repo/$vod_native_path"
vod_original="$vod_out/NativeVideoView.corrected.kt"
vod_base=8161d23ac657a76907586effff17bee74f7d0ffe
vod_phase=setup
vod_pid=''
mkdir -p "$vod_out"
cp "$vod_native" "$vod_original"
git rev-parse HEAD > "$vod_out/source-sha.txt"
mkdir -p "$vod_out/host"
cp "$vod_host/pubspec.yaml" "$vod_host/pubspec.lock" "$vod_host/.flutter-plugins-dependencies" "$vod_out/host/"

vod_collect() {
  local vod_phase_out="$vod_out/$vod_phase"
  mkdir -p "$vod_phase_out"
  if adb -s "$vod_serial" get-state >/dev/null 2>&1; then
    adb -s "$vod_serial" logcat -d > "$vod_phase_out/logcat.txt" 2>&1 || true
    adb -s "$vod_serial" exec-out screencap -p > "$vod_phase_out/screen.png" 2>/dev/null || true
    adb -s "$vod_serial" pull \
      /sdcard/Android/data/com.manzilionellm.native_video_player.test/files/contrast-pixels/recovery \
      "$vod_phase_out/" > "$vod_phase_out/pull.txt" 2>&1 || true
  fi
  local vod_build
  for vod_build in "$vod_host/build/native_video_player" \
    "$vod_repo/android-app/packages/native_video_player/android/build"; do
    if [[ -d "$vod_build/outputs/androidTest-results" ]]; then
      mkdir -p "$vod_phase_out/junit"
      cp -R "$vod_build/outputs/androidTest-results/." "$vod_phase_out/junit/"
    fi
  done
}

vod_cleanup() {
  local vod_status=$?
  trap - EXIT
  cp "$vod_original" "$vod_native"
  vod_collect
  if [[ -n "$vod_pid" ]]; then
    adb -s "$vod_serial" emu kill >/dev/null 2>&1 || true
    kill "$vod_pid" >/dev/null 2>&1 || true
  fi
  exit "$vod_status"
}
trap vod_cleanup EXIT

sdkmanager platform-tools emulator 'platforms;android-35' 'build-tools;35.0.0' "$vod_image" \
  > "$vod_out/sdk-install.txt" 2>&1
printf 'no\n' | avdmanager create avd --force --name "$vod_avd" \
  --package "$vod_image" --device pixel_2 > "$vod_out/avd-create.txt" 2>&1
"$vod_sdk/emulator/emulator" -avd "$vod_avd" -port 5554 \
  -no-window -no-audio -no-boot-anim -no-snapshot -wipe-data \
  -gpu swiftshader -accel on -memory 2048 -cores 2 \
  -camera-back none -camera-front none > "$vod_out/emulator.txt" 2>&1 &
vod_pid=$!
vod_booted=false
for ((vod_attempt=0; vod_attempt<120; vod_attempt++)); do
  kill -0 "$vod_pid"
  if [[ "$(adb -s "$vod_serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == 1 ]]; then
    vod_booted=true
    break
  fi
  sleep 5
done
test "$vod_booted" = true
adb -s "$vod_serial" shell settings put global window_animation_scale 0
adb -s "$vod_serial" shell settings put global transition_animation_scale 0
adb -s "$vod_serial" shell settings put global animator_duration_scale 0
adb -s "$vod_serial" shell svc power stayon true
adb -s "$vod_serial" shell input keyevent 82
export ANDROID_SERIAL="$vod_serial"

vod_run() {
  local vod_classes="$1"
  mkdir -p "$vod_out/$vod_phase"
  adb -s "$vod_serial" logcat -c
  (cd "$vod_host/android" && ./gradlew :native_video_player:connectedDebugAndroidTest \
    "-Pandroid.testInstrumentationRunnerArguments.class=$vod_classes" \
    -Pandroid.injected.androidTest.leaveApksInstalledAfterRun=true \
    '-Dorg.gradle.jvmargs=-Xmx4g -XX:MaxMetaspaceSize=1g' \
    --max-workers=2 --no-daemon --stacktrace) 2>&1 | tee "$vod_out/$vod_phase/gradle.txt"
}

# Le test ajouté doit échouer sur le fichier natif de la version123 réelle,
# avec l'assertion de préparation prématurée, pas sur une panne du banc.
vod_phase=before
git show "$vod_base:$vod_native_path" > "$vod_native"
if vod_run 'com.manzilionellm.native_video_player.NativeRecoveryPlaybackTest#vodWithoutSurface_waitsPastLegacyTimeout_thenKeepsRequestedPositionAndPause'; then
  printf 'Le défaut de la version123 n’a pas été détecté.\n' >&2
  exit 1
fi
vod_collect
python3 - "$vod_out/before/junit" <<'PY'
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
cases = [c for path in Path(sys.argv[1]).rglob('*.xml')
         for c in ET.parse(path).getroot().iter('testcase')
         if c.get('name') == 'vodWithoutSurface_waitsPastLegacyTimeout_thenKeepsRequestedPositionAndPause']
assert len(cases) == 1, 'Régression native non exécutée une seule fois.'
case = cases[0]
assert case.find('error') is None and case.find('skipped') is None
failure = case.find('failure')
assert failure is not None and 'VOD_PREPARED_WITHOUT_SURFACE' in (failure.get('message', '') + (failure.text or '')), 'Échec différent de la préparation prématurée.'
PY

# Restaurer le seul fichier produit modifié ; aucune preuve précédente ne
# doit pouvoir satisfaire le second passage du vrai lecteur.
cp "$vod_original" "$vod_native"
git diff --exit-code -- "$vod_native_path"
rm -rf "$vod_host/build/native_video_player/outputs/androidTest-results" \
  "$vod_host/build/native_video_player/reports/androidTests" \
  "$vod_repo/android-app/packages/native_video_player/android/build/outputs/androidTest-results" \
  "$vod_repo/android-app/packages/native_video_player/android/build/reports/androidTests"
adb -s "$vod_serial" shell rm -rf \
  /sdcard/Android/data/com.manzilionellm.native_video_player.test/files/contrast-pixels/recovery
vod_phase=after
vod_run 'com.manzilionellm.native_video_player.NativeRecoveryPlaybackTest#vodWithoutSurface_waitsPastLegacyTimeout_thenKeepsRequestedPositionAndPause,com.manzilionellm.native_video_player.NativeRecoveryPlaybackTest#sourceChangeSilenceBackgroundCastAndDispose_cancelPendingSurfacePrepare,com.manzilionellm.native_video_player.NativeRecoveryPlaybackTest#liveWithoutSurface_keepsItsImmediatePreparation,com.manzilionellm.native_video_player.NativeRecoveryPlaybackTest#missingSurfaceTimeout_failsWithoutPreparing_thenRequiresExplicitRetry'
vod_collect
python3 - "$vod_out/after" <<'PY'
from pathlib import Path
import json
import sys
import xml.etree.ElementTree as ET
out = Path(sys.argv[1])
expected = {'vodWithoutSurface_waitsPastLegacyTimeout_thenKeepsRequestedPositionAndPause',
            'sourceChangeSilenceBackgroundCastAndDispose_cancelPendingSurfacePrepare',
            'liveWithoutSurface_keepsItsImmediatePreparation',
            'missingSurfaceTimeout_failsWithoutPreparing_thenRequiresExplicitRetry'}
cases = [c for path in (out / 'junit').rglob('*.xml') for c in ET.parse(path).getroot().iter('testcase')]
assert {c.get('name') for c in cases} == expected and len(cases) == 4, 'Les quatre régressions doivent être réellement exécutées.'
assert not any(c.find(tag) is not None for c in cases for tag in ('error', 'failure', 'skipped'))
proofs = ['vod-surface-pause', 'live-surface-unchanged', 'surface-timeout-retry'] + [f'surface-cancel-{name}' for name in ('new-url', 'silence', 'background', 'suspendForCast', 'dispose')]
for name in proofs:
    assert json.loads((out / 'recovery' / f'{name}.json').read_text()).get('passed') is True, name
print('Préparation VOD : ancien défaut détecté, pause/position et annulations corrigées, Direct inchangé.')
PY
