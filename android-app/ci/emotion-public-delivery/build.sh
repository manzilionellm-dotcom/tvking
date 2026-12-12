#!/usr/bin/env bash
# Public test APK delivery, authorized separately from app-store publication.
# No playlist or provider credentials are accepted by this build.
set -euo pipefail
: "${EMOTION_APK_BUILD_SOURCE_9:?temporary APK artifact source required}"
archive_sha='7d12bdce1fffe3938151d78b8ee714332f901c5dd3be30b4371cfc0b3b58ccc0'
apk_sha='de6c7ee4ef7d340e6ec255281e38f943bb38fc36a2f1dfd25d2d402e0102dd4b'
temporary_dir="$(mktemp -d)"
trap 'rm -rf "$temporary_dir"' EXIT
curl -fsL --retry 2 --max-time 240 --output "$temporary_dir/test9.zip" "$EMOTION_APK_BUILD_SOURCE_9"
printf '%s  %s\n' "$archive_sha" "$temporary_dir/test9.zip" | sha256sum -c
unzip -Z1 "$temporary_dir/test9.zip" > "$temporary_dir/entries.txt"
test "$(grep -cxF 'Emotion-TV-Test-9.apk' "$temporary_dir/entries.txt")" = 1
test "$(grep -cxF 'build.json' "$temporary_dir/entries.txt")" = 1
mkdir -p out
unzip -p "$temporary_dir/test9.zip" Emotion-TV-Test-9.apk > out/Emotion-TV-Test-9.apk
printf '%s  %s\n' "$apk_sha" out/Emotion-TV-Test-9.apk | sha256sum -c
unzip -tq out/Emotion-TV-Test-9.apk
unzip -p "$temporary_dir/test9.zip" build.json > "$temporary_dir/build.json"
node - "$temporary_dir/build.json" <<'JS'
const fs = require('node:fs');
const assert = require('node:assert/strict');
const build = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
assert.equal(build.file, 'Emotion-TV-Test-9.apk');
assert.equal(build.package, 'com.manzilionellm.tvking.emotionreview3');
assert.equal(build.label, 'Emotion TV (test 9)');
assert.equal(build.versionName, '0.4.0-emotion-test.9');
assert.equal(build.versionCode, 13);
assert.equal(build.bytes, 200356364);
assert.equal(build.bytes, fs.statSync('out/Emotion-TV-Test-9.apk').size);
assert.equal(build.sha256, 'de6c7ee4ef7d340e6ec255281e38f943bb38fc36a2f1dfd25d2d402e0102dd4b');
assert.equal(build.sourceCommit, '009ca4098ef934e8729afa4f97b8fa02772faa99');
assert.equal(String(build.runId), '48965435013');
assert.deepEqual([...build.abis].sort(), ['arm64-v8a', 'armeabi-v7a', 'x86_64']);
fs.writeFileSync('out/release.json', JSON.stringify({
  ...build,
  distribution: 'public-test-apk',
  signing: 'Android debug certificate; not an app-store release',
  signingCertificateSha256: 'e20223135a077ce325ed808dda45b5238352b0afc0c3c79a05d532f06d4c5a85',
  privatePlaylistIncluded: false,
  validation: {
    automatedFlutterTestsPassed: 140,
    privateFrance2Playback: 'not_verified',
    measuredPerformanceClaim: null
  }
}, null, 2) + '\n');
JS
printf '%s  Emotion-TV-Test-9.apk\n' "$apk_sha" > out/sha256.txt
cp index.html out/index.html

python3 evidence.py
