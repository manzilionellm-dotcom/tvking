#!/usr/bin/env bash
# Livraison statique de l'APK de revue : la source temporaire reste une
# variable sensible Vercel, et les deux empreintes fixent les octets livrés.
set -euo pipefail
archive_sha="${1:?empreinte SHA-256 archive requise}"
apk_sha="${2:?empreinte SHA-256 APK requise}"
run_id="${3:?run GitHub requis}"
source_commit="${4:?commit source requis}"
[[ "$archive_sha" =~ ^[a-f0-9]{64}$ && "$apk_sha" =~ ^[a-f0-9]{64}$ ]]
[[ "$run_id" =~ ^[0-9]+$ && "$source_commit" =~ ^[a-f0-9]{40}$ ]]
: "${EMOTION_APK_BUILD_SOURCE_8:?source privee artefact absente}"
temporary_dir="$(mktemp -d)"
trap 'rm -rf "$temporary_dir"' EXIT
curl -fsL --retry 2 --max-time 240 --output "$temporary_dir/review.zip" "$EMOTION_APK_BUILD_SOURCE_8"
printf '%s  %s\n' "$archive_sha" "$temporary_dir/review.zip" | sha256sum -c
unzip -Z1 "$temporary_dir/review.zip" > "$temporary_dir/archive-entries.txt"
# Les preuves de signature et le manifeste peuvent accompagner l'APK dans
# l'artefact CI. Seul l'APK nommé exactement ici devient téléchargeable.
test "$(grep -cxF 'Emotion-TV-Test-8.apk' "$temporary_dir/archive-entries.txt")" = 1
mkdir -p out
unzip -p "$temporary_dir/review.zip" 'Emotion-TV-Test-8.apk' > out/Emotion-TV-Test-8.apk
printf '%s  %s\n' "$apk_sha" 'out/Emotion-TV-Test-8.apk' | sha256sum -c
unzip -tq out/Emotion-TV-Test-8.apk
unzip -Z1 out/Emotion-TV-Test-8.apk > "$temporary_dir/entries.txt"
for abi in armeabi-v7a arm64-v8a x86_64; do
  grep -Fx "lib/$abi/libapp.so" "$temporary_dir/entries.txt"
  grep -Fx "lib/$abi/libflutter.so" "$temporary_dir/entries.txt"
done
# Cette page renvoie vers le brouillon Atlas ; aucun second éditeur ni réglage.
mkdir -p out/emotion-assets
for asset in panel-preview.html emotion-assets/wordmark.png emotion-assets/coast.webp emotion-assets/mountain.webp; do
  test "$(grep -cxF "$asset" "$temporary_dir/archive-entries.txt")" = 1
  unzip -p "$temporary_dir/review.zip" "$asset" > "out/$asset"
done
printf '%s  Emotion-TV-Test-8.apk\n' "$apk_sha" > out/sha256.txt
# Les métadonnées doivent provenir du même artefact que le binaire, afin de
# ne jamais annoncer un ancien numéro de build après une correction native.
test "$(grep -cxF 'build.json' "$temporary_dir/archive-entries.txt")" = 1
unzip -p "$temporary_dir/review.zip" build.json > "$temporary_dir/build.json"
node - "$temporary_dir/build.json" "$apk_sha" "$run_id" "$source_commit" <<'JS'
const fs = require('node:fs');
const assert = require('node:assert/strict');
const [metadataPath, sha256, runId, sourceCommit] = process.argv.slice(2);
const build = JSON.parse(fs.readFileSync(metadataPath, 'utf8'));
assert.equal(build.file, 'Emotion-TV-Test-8.apk');
assert.equal(build.package, 'com.manzilionellm.tvking.emotionreview3');
assert.equal(build.label, 'Emotion TV (test 8)');
assert.equal(build.versionName, '0.4.0-emotion-test.8');
assert.ok(Number.isInteger(build.versionCode) && build.versionCode > 0);
assert.equal(build.bytes, fs.statSync('out/Emotion-TV-Test-8.apk').size);
assert.equal(build.sha256, sha256);
assert.equal(String(build.runId), runId);
assert.equal(build.sourceCommit, sourceCommit);
assert.deepEqual([...build.abis].sort(), ['arm64-v8a', 'armeabi-v7a', 'x86_64']);
fs.writeFileSync('out/release.json', JSON.stringify({
  name: build.label, package: build.package, versionName: build.versionName,
  versionCode: build.versionCode, bytes: build.bytes, sha256,
  githubRun: runId, sourceCommit, architectures: build.abis,
  distribution: 'private-preview',
}, null, 2) + '\n');
JS
cat > out/index.html <<'EOF'
<!doctype html>
<html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Emotion TV (test 8)</title>
<style>body{margin:0;background:#100e0b;color:#f7f1e7;font:18px/1.6 system-ui,sans-serif;display:grid;min-height:100vh;place-items:center}main{max-width:620px;padding:32px}h1{line-height:1.15}a.download{display:inline-block;background:#eab45f;color:#15100b;text-decoration:none;padding:16px 24px;border-radius:12px;font-weight:700}a:focus-visible{outline:3px solid white;outline-offset:5px}.muted{color:#c4b8a5}</style>
<main><p class="muted">ESSAI PRIVÉ · ANDROID ET ANDROID TV</p><h1>Emotion TV<br>(test 8)</h1><p>Nouveau logo, démarrage sans attente, vos listes personnelles et le lecteur existant.</p><p><a class="download" href="/Emotion-TV-Test-8.apk" download>Télécharger l’APK</a></p><p class="muted">Android 7 ou plus récent. Aucun fichier ZIP à extraire. L’essai 8 s’installe à côté de 7 MOTION et de l’essai 2.</p><p class="muted"><strong>Désinstallez d’abord « Emotion TV (test 7) » ou un essai précédent</strong> s’il est présent : l’essai 8 garde le même identifiant pour Atlas, mais chaque essai a sa propre signature de test, donc Android refuse la mise à jour par-dessus. Votre liste sera à ajouter de nouveau.</p><p class="muted">Ouvrez l’application, ajoutez votre liste autorisée, puis validez le démarrage et la navigation sur votre appareil.</p></main></html>
EOF
