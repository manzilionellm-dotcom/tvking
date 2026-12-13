#!/usr/bin/env bash
# Exécute les OCTETS du candidat signé, pas une variante instrumentée.
# Tous les changements Android ci-dessous restent dans un AVD éphémère.
set -euo pipefail
apk="$(readlink -f "${1:?APK requis}")"
out="$(mkdir -p "${2:?preuves requises}" && readlink -f "$2")"
profile="${3:?phone ou tv requis}"
expected_code="${EMOTION_EXPECTED_VERSION_CODE:-12}"
expected_version=0.4.0-emotion-test.8
expected_label='Emotion TV (test 8)'
if [[ "$expected_code" == 12012 && "${EMOTION_VIDEO_QA:-0}" == 1 && -n "${EMOTION_FOCUS_TEST:-}" ]]; then
  expected_version=0.4.0-emotion-test.8-video.5
  expected_label='Emotion TV (test 8 vidéo 5)'
elif [[ "$expected_code" == 12011 && "${EMOTION_VIDEO_QA:-0}" == 1 && -n "${EMOTION_FOCUS_TEST:-}" ]]; then
  expected_version=0.4.0-emotion-test.8-video.4
  expected_label='Emotion TV (test 8 vidéo 4)'
elif [[ "$expected_code" == 12010 && "${EMOTION_VIDEO_QA:-0}" == 1 && -n "${EMOTION_FOCUS_TEST:-}" ]]; then
  expected_version=0.4.0-emotion-test.8-video.3
  expected_label='Emotion TV (test 8 vidéo 3)'
elif [[ "$expected_code" == 12009 && "${EMOTION_VIDEO_QA:-0}" == 1 && -n "${EMOTION_FOCUS_TEST:-}" ]]; then
  expected_version=0.4.0-emotion-test.8-video.2
  expected_label='Emotion TV (test 8 vidéo 2)'
elif [[ "$expected_code" == 12008 && "${EMOTION_VIDEO_QA:-0}" == 1 ]]; then
  expected_version=0.4.0-emotion-test.8-video.1
  expected_label='Emotion TV (test 8 vidéo 1)'
elif [[ "$expected_code" != 12 || "${EMOTION_VIDEO_QA:-0}" == 1 ]]; then
  exit 2
fi
candidate_package=com.manzilionellm.tvking.emotionreview3
baseline_package=com.manzilionellm.tvking.emotionreview2
[[ "$expected_code" =~ ^[0-9]+$ ]] || { echo "Code de version attendu non numérique" >&2; exit 2; }
case "$profile" in
  phone) image='system-images;android-30;google_apis;x86_64'; device=pixel_2 ;;
  tv) image='system-images;android-36;android-tv;x86_64'; device=tv_1080p ;;
  *) echo 'Profil non autorisé' >&2; exit 2 ;;
esac
scripts="$(cd "$(dirname "$0")" && pwd)"
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK Android absent}}"
serial=emulator-5554
emu_pid=''
media_pid=''
cleanup() {
  status=$?
  adb -s "$serial" logcat -d -b crash > "$out/crash.txt" 2>/dev/null || true
  if [[ -n "$emu_pid" ]]; then
    adb -s "$serial" emu kill >/dev/null 2>&1 || true
    kill "$emu_pid" >/dev/null 2>&1 || true
  fi
  if [[ -n "$media_pid" ]]; then kill "$media_pid" >/dev/null 2>&1 || true; fi
  # L'émulateur peut journaliser sa clé ADB publique ; elle n'est pas utile
  # pour diagnostiquer l'app et ne doit pas figurer dans les preuves livrées.
  python3 - "$out/emulator.txt" <<'PY'
import pathlib, re, sys
p = pathlib.Path(sys.argv[1])
if p.exists():
    text = p.read_text(errors='replace')
    text = re.sub(r'(?im)^.*(?:public key|adbkey|adb auth key).*$', '[ADB identity redacted]', text)
    text = re.sub(r'[A-Za-z0-9+/]{200,}={0,2}', '[encoded value redacted]', text)
    p.write_text(text)
PY
  echo "$status" > "$out/exit-code.txt"
  # Copie bornée des vidéos et captures clés dans le journal du job, même en
  # cas d'échec : un relecteur sans accès aux artefacts peut les vérifier.
  if [[ "${EMOTION_HD_QA:-0}" != 1 ]]; then
    /usr/bin/python3 "$scripts/export_evidence.py" "$out" "$profile" || true
  fi
  exit "$status"
}
trap cleanup EXIT
timeout 420 sdkmanager platform-tools emulator 'build-tools;36.0.0' "$image" \
  </dev/null > "$out/sdk-install.txt" 2>&1
"$sdk/build-tools/36.0.0/apksigner" verify --verbose --print-certs "$apk" > "$out/signature.txt"
"$sdk/build-tools/36.0.0/aapt2" dump badging "$apk" > "$out/badging.txt"
grep -Fq "name='$candidate_package' versionCode='$expected_code' versionName='$expected_version'" "$out/badging.txt"
grep -Fq "application-label:'$expected_label'" "$out/badging.txt"
grep -Fq 'leanback-launchable-activity:' "$out/badging.txt"
sha256sum "$apk" > "$out/apk-sha256.txt"
printf 'no\n' | avdmanager create avd --force --name emotion_review \
  --package "$image" --device "$device" > "$out/avd-create.txt" 2>&1
# Les mires utilisent 127.0.0.1 via adb reverse ; aucun DNS externe dans cet AVD de QA.
# Le panel de production ne reçoit ni inscription ni mutation de ce test.
"$sdk/emulator/emulator" -avd emotion_review -port 5554 \
  -no-window -no-audio -no-snapshot -wipe-data -no-boot-anim \
  -gpu swiftshader -accel on -memory 3072 -cores 2 -dns-server 127.0.0.1 \
  -camera-back none -camera-front none > "$out/emulator.txt" 2>&1 &
emu_pid=$!
booted=false
for ((i=0; i<120; i++)); do
  kill -0 "$emu_pid"
  if [[ "$(adb -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == 1 ]]; then
    booted=true
    break
  fi
  sleep 3
done
test "$booted" = true
adb -s "$serial" root > "$out/adb-root.txt" 2>&1 || true
timeout 60 adb -s "$serial" wait-for-device
# Android TV officiel est une image utilisateur : adbd non root est normal.
# Les parcours UI n'exigent pas root ; seules les injections de données privées
# seront déclarées non exécutées par smoke.py quand cette capacité manque.
adb -s "$serial" shell id -u | tr -d '\r' > "$out/adb-shell-uid.txt"
test "$(adb -s "$serial" shell getprop ro.kernel.qemu | tr -d '\r')" = 1
adb -s "$serial" shell getprop ro.product.cpu.abilist > "$out/device-abis.txt"
grep -q x86_64 "$out/device-abis.txt"
adb -s "$serial" shell pm list features > "$out/device-features.txt"
if [[ "$profile" == tv ]]; then
  grep -q 'android.software.leanback' "$out/device-features.txt"
  adb -s "$serial" shell wm size 1920x1080
  adb -s "$serial" shell wm density 240
else
  adb -s "$serial" shell wm size 780x1688
  adb -s "$serial" shell wm density 320
fi
adb -s "$serial" shell svc power stayon true
adb -s "$serial" shell settings put global window_animation_scale 0
adb -s "$serial" shell settings put global transition_animation_scale 1
# Garder les animations de l'app actives : le démarrage doit traverser
# l'intro Emotion normale, pas uniquement le chemin de mouvement réduit.
adb -s "$serial" shell settings put global animator_duration_scale 1
adb -s "$serial" shell settings get global animator_duration_scale > "$out/animator-duration-scale.txt"
if [[ "${EMOTION_QA_TOUCH_TRACE:-0}" == 1 ]]; then
  # Diagnostic visuel limité à l'AVD éphémère, jamais à un appareil client.
  adb -s "$serial" shell settings put system show_touches 1
  adb -s "$serial" shell settings put system pointer_location 1
  adb -s "$serial" shell settings get system show_touches > "$out/show-touches.txt"
  adb -s "$serial" shell settings get system pointer_location > "$out/pointer-location.txt"
fi
adb -s "$serial" shell input keyevent KEYCODE_WAKEUP
adb -s "$serial" shell input keyevent KEYCODE_MENU
if [[ "${EMOTION_HD_QA:-0}" == 1 ]]; then
  # L'émulateur est jetable et vient de démarrer avec -wipe-data.
  if adb -s "$serial" shell pm path "$candidate_package" | grep -q '^package:'; then
    adb -s "$serial" uninstall "$candidate_package" >/dev/null
  fi
fi
adb -s "$serial" install --no-streaming "$apk" > "$out/install.txt" 2>&1
grep -q Success "$out/install.txt"
installed="$(adb -s "$serial" shell pm path "$candidate_package" | tr -d '\r' | sed -n 's/^package://p')"
test -n "$installed"
adb -s "$serial" shell sha256sum "$installed" > "$out/installed-sha256.txt"
test "$(awk '{print $1}' "$out/apk-sha256.txt")" = "$(awk '{print $1}' "$out/installed-sha256.txt")"
if [[ -n "${EMOTION_BASELINE_APK:-}" ]]; then
  baseline_apk="$(readlink -f "$EMOTION_BASELINE_APK")"
  test "$(sha256sum "$baseline_apk" | awk '{print $1}')" = 88230d1368cafc9f0321b3e4e086456b4d5c6fb5cf5e67ad48caf3d1b492372a
  "$sdk/build-tools/36.0.0/apksigner" verify --verbose --print-certs "$baseline_apk" > "$out/baseline-signature.txt"
  "$sdk/build-tools/36.0.0/aapt2" dump badging "$baseline_apk" > "$out/baseline-badging.txt"
  grep -Fq "name='$baseline_package' versionCode='5' versionName='0.4.0-emotion-test.2'" "$out/baseline-badging.txt"
  adb -s "$serial" install --no-streaming "$baseline_apk" > "$out/baseline-install.txt" 2>&1
  grep -q Success "$out/baseline-install.txt"
  baseline_installed="$(adb -s "$serial" shell pm path "$baseline_package" | tr -d '\r' | sed -n 's/^package://p')"
  test -n "$baseline_installed"
  adb -s "$serial" shell sha256sum "$baseline_installed" > "$out/baseline-installed-sha256.txt"
  test "$(awk '{print $1}' "$out/baseline-installed-sha256.txt")" = 88230d1368cafc9f0321b3e4e086456b4d5c6fb5cf5e67ad48caf3d1b492372a
  # La présence simultanée de deux chemins APK distincts prouve la coexistence
  # dans cet AVD. Aucun paquet 7 MOTION ni premier essai n'est remplacé.
  printf '%s %s\n%s %s\n' "$candidate_package" "$installed" "$baseline_package" "$baseline_installed" > "$out/coexistence.txt"
fi
if [[ -n "${EMOTION_FOCUS_TEST:-}" ]]; then
  # Empreintes seules, aucun chemin contenant une identité d'installation.
  mkdir -p "$out/proof"
  awk '{print $1}' "$out/apk-sha256.txt" "$out/installed-sha256.txt" > "$out/proof/sha256.txt"
  awk '/certificate SHA-256 digest:/ {print $NF}' "$out/signature.txt" > "$out/proof/cert.txt"
  printf '%s\n' "$expected_code" "$expected_version" "$profile" > "$out/proof/identity.txt"
  echo "APK installé vérifié sur $profile, code $expected_code"
fi
media="$RUNNER_TEMP/emotion-media-$profile"
bash "$scripts/make_test_media.sh" "$media"
if [[ "${EMOTION_HD_QA:-0}" == 1 ]]; then
  bash "$scripts/hd_media.sh" "$media"
  cp "$media"/{direct,sports}.json "$out/"
fi
python3 -u "$scripts/media_server.py" --directory "$media" --release-file "$out/slow-source-release" \
  > "$out/media-http.txt" 2>&1 &
media_pid=$!
adb -s "$serial" reverse tcp:18472 tcp:18472
if [[ "${EMOTION_HD_QA:-0}" == 1 ]]; then
  if [[ "${EMOTION_FOCUS_TEST:-}" == compare ]]; then
    # Même image démarrée, même serveur et mêmes octets des deux mires.
    # Les signatures de test peuvent différer : retrait entre les deux.
    test "$expected_code" = 12012
    old="$(readlink -f "${EMOTION_COMPARE_APK:?Référence 12008 requise}")"
    function compare_installed() {
      local code="$1" dir="$out/measure-$1" dest="$out/proof/$1" verdict=0
      mkdir -p "$dir" "$dest"
      ln -s "$dest" "$dir/proof"
      ln -s "$out/media-http.txt" "$dir/media-http.txt"
      ln -s "$out/slow-source-release" "$dir/slow-source-release"
      cp "$media"/{direct,sports}.json "$dest/"
      for setting in transition_animation_scale animator_duration_scale; do
        adb -s "$serial" shell settings get global "$setting" > "$dest/$setting.txt"
      done
      EMOTION_EXPECTED_VERSION_CODE="$code" /usr/bin/python3 "$scripts/compare_motion.py" \
        "$serial" "$dir" "$profile" >"$RUNNER_TEMP/qa-ui-$code.txt" 2>&1 || verdict=$?
      echo "$verdict" > "$dest/exit-code.txt"
      echo "Mesures $code sur $profile terminées (code $verdict)"
    }
    mkdir -p "$out/proof/12012" "$out/proof/12008"
    mv "$out/proof"/{sha256,cert,identity}.txt "$out/proof/12012/"
    compare_installed 12012
    oldproof="$out/proof/12008"
    oldhash="$(sha256sum "$old" | awk '{print $1}')"
    test "$oldhash" = b8c6369fc1901baed7b019539e1d01777334d44f04e33894d49925a5e69597c8
    "$sdk/build-tools/36.0.0/apksigner" verify --verbose --print-certs "$old" > "$out/old-cert.txt"
    "$sdk/build-tools/36.0.0/aapt2" dump badging "$old" > "$out/old-badging.txt"
    grep -Fq "name='$candidate_package' versionCode='12008' versionName='0.4.0-emotion-test.8-video.1'" "$out/old-badging.txt"
    grep -Fq "application-label:'Emotion TV (test 8 vidéo 1)'" "$out/old-badging.txt"
    grep -Fq 'leanback-launchable-activity:' "$out/old-badging.txt"
    adb -s "$serial" shell am force-stop "$candidate_package"
    adb -s "$serial" uninstall "$candidate_package" > "$out/remove-candidate.txt"
    adb -s "$serial" install --no-streaming "$old" > "$out/old-install.txt" 2>&1
    grep -q Success "$out/old-install.txt"
    remote="$(adb -s "$serial" shell pm path "$candidate_package" | tr -d '\r' | sed -n 's/^package://p')"
    test -n "$remote"
    remotehash="$(adb -s "$serial" shell sha256sum "$remote" | tr -d '\r' | awk '{print $1}')"
    test "$remotehash" = "$oldhash"
    printf '%s\n' "$oldhash" "$remotehash" > "$oldproof/sha256.txt"
    awk '/certificate SHA-256 digest:/ {print $NF}' "$out/old-cert.txt" > "$oldproof/cert.txt"
    printf '%s\n' 12008 0.4.0-emotion-test.8-video.1 "$profile" > "$oldproof/identity.txt"
    compare_installed 12008
    # Un échec produit du témoin historique est un résultat du comparatif.
    # Un arrêt du banc ou un défaut du candidat, eux, font échouer le job.
    test "$(cat "$oldproof/exit-code.txt")" -le 1
    exit "$(cat "$out/proof/12012/exit-code.txt")"
  fi
  probe=hd_video.py
  if [[ "${EMOTION_EIGHT_REPLAY:-0}" == 1 ]]; then probe=probe_eight.py; fi
  if [[ "${EMOTION_EIGHT_SURFACE:-0}" == 1 ]]; then probe=surface_eight.py; fi
  if [[ "${EMOTION_VIDEO_QA:-0}" == 1 && "${EMOTION_EIGHT_REPLAY:-0}" != 1 ]]; then probe=video_regression.py; fi
  if [[ -n "${EMOTION_FOCUS_TEST:-}" ]]; then
    probe=fullscreen_review.py
    echo "Contrôle sur AVD prêt"
  fi
  /usr/bin/python3 "$scripts/$probe" "$serial" "$out" "$profile" >"$RUNNER_TEMP/qa-ui.txt" 2>&1 || {
    grep -E '^  File .+line [0-9]+, in [a-zA-Z_]+$' "$RUNNER_TEMP/qa-ui.txt" | sed -E 's#^.*[/]##' | tail -6
    exit 1
  }
  exit 0
fi
if [[ -n "${EMOTION_BASELINE_APK:-}" ]]; then
  benchmark_status=0
  /usr/bin/python3 "$scripts/benchmark.py" --serial "$serial" --out "$out/benchmark" \
    --profile "$profile" --media-dir "$media" --http-log "$out/media-http.txt" || benchmark_status=$?
  printf '%s\n' "$benchmark_status" > "$out/benchmark-exit-code.txt"
  # Un échec historique ou une collecte benchmark interrompue ne doit pas
  # supprimer les vérifications possibles du candidat. Le rapport le garde.
  adb -s "$serial" shell am force-stop "$baseline_package"
  adb -s "$serial" shell am force-stop "$candidate_package"
  adb -s "$serial" shell pm clear "$candidate_package" > "$out/post-benchmark-clear.txt"
fi
/usr/bin/python3 "$scripts/smoke.py" --serial "$serial" --out "$out" --profile "$profile"
