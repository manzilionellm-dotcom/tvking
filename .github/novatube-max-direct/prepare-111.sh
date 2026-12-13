#!/usr/bin/env bash
# Reconstruction du fichier déjà signé hors CI. Aucun secret de signature requis.
set -euo pipefail
recipe="$DIR/apk-1.0.11.publication.json"
jq -e --arg head "$BUILD_HEAD" --arg source "$SOURCE_SHA" --arg run "$BUILD_RUN" \
  --arg base "$BASE_SHA" --arg final "$FINAL_SHA" --arg patch "$PATCH_SHA" --arg old "$PREVIOUS_SHA" \
  '.app_sha == $head and .source_sha == $source and .build_run_id == $run and
   .base_sha256 == $base and .final_sha256 == $final and .patch_sha256 == $patch and .previous_sha256 == $old' \
   "$recipe" >/dev/null
jq -e --arg source "$SOURCE_SHA" --arg run "$BUILD_RUN" \
  '.APP_SHA == $source and .GITHUB_RUN_ID == $run and .NOVATUBE_VERSION_CODE == "1795880015" and
   .NOVATUBE_VERSION_NAME == "1.0.11" and .ZUNO_APP_ID == "com.sevenmotion.novatube.tv" and .signing == "unsigned"' \
   base/aab-build-identity.json >/dev/null
printf '%s  base/universal-base.apk\n' "$BASE_SHA" | sha256sum --check
base64 --decode "$DIR/apk-1.0.11.patch.zst.b64" > "$RUNNER_TEMP/patch-111.zst"
printf '%s  %s\n' "$PATCH_SHA" "$RUNNER_TEMP/patch-111.zst" | sha256sum --check
zstd -d --memory=512MB --patch-from=base/universal-base.apk "$RUNNER_TEMP/patch-111.zst" -o signed.apk
printf '%s  signed.apk\n' "$FINAL_SHA" | sha256sum --check
bt=$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)
verify_apk() {
  local file=$1 version=$2 code=$3
  "$bt/apksigner" verify --verbose --print-certs "$file" > "$RUNNER_TEMP/$file-certs.txt"
  grep -Fx 'Number of signers: 1' "$RUNNER_TEMP/$file-certs.txt"
  cert=$(sed -nE 's/^.*[[:space:]]certificate SHA-256 digest: ([0-9a-f]{64})$/\1/p' "$RUNNER_TEMP/$file-certs.txt" | sort -u)
  test "$cert" = "$FINAL_CERT"
  "$bt/aapt2" dump badging "$file" > "$RUNNER_TEMP/$file-badging.txt"
  grep -F "package: name='com.sevenmotion.novatube.tv' versionCode='$code' versionName='$version'" "$RUNNER_TEMP/$file-badging.txt"
  grep -Eq "^(minSdkVersion|sdkVersion):'24'$" "$RUNNER_TEMP/$file-badging.txt"
  grep -Eq "^targetSdkVersion:'36'$" "$RUNNER_TEMP/$file-badging.txt"
  "$bt/aapt2" dump xmltree --file AndroidManifest.xml "$file" > "$RUNNER_TEMP/$file-manifest.txt"
  grep -Fq 'android.intent.category.LEANBACK_LAUNCHER' "$RUNNER_TEMP/$file-manifest.txt"
  grep -Fq 'android.intent.category.LAUNCHER' "$RUNNER_TEMP/$file-manifest.txt"
}
verify_apk signed.apk 1.0.11 1795880015
if [[ "${1:-}" == upgrade ]]; then
  curl --disable --fail --silent --show-error --location --retry 2 --max-time 120 \
    --proto '=https' --proto-redir '=https' \
    https://github.com/manzilionellm-dotcom/tvking/releases/download/novatube-max-direct/NOVATUBE-MAX-1.0.9.apk -o previous.apk
  printf '%s  previous.apk\n' "$PREVIOUS_SHA" | sha256sum --check
  verify_apk previous.apk 1.0.9 1795880004
  printf 'FINAL_APK=%s/signed.apk\nPREVIOUS_APK=%s/previous.apk\n' "$GITHUB_WORKSPACE" "$GITHUB_WORKSPACE" >> "$GITHUB_ENV"
fi
