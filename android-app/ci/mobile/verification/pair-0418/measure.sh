#!/usr/bin/env bash
# Requires the two signed APKs fetched from their official runs, with signer,
# package, version and manifest already checked on the host.
set -euo pipefail
: "${PAIR_A_APK:?}" "${PAIR_B_APK:?}" "${PAIR_A_SHA:?}" "${PAIR_B_SHA:?}"
[[ "$PAIR_A_SHA" =~ ^[a-f0-9]{64}$ && "$PAIR_B_SHA" =~ ^[a-f0-9]{64}$ && "$PAIR_A_SHA" != "$PAIR_B_SHA" ]]
echo "$PAIR_A_SHA  $PAIR_A_APK" | sha256sum --check
echo "$PAIR_B_SHA  $PAIR_B_APK" | sha256sum --check
export LAB_PACKAGE=com.manzilionellm.tvking.lab SEVEN_API=35 SEVEN_FIXTURE_SD=1 SEVEN_SEED_VIDEO=1 PYTHONUNBUFFERED=1
root=android-app/ci/mobile
lab="$root/verification/lab"
mkdir -p results
cp -n "$root/lab/"*.* "$lab/"
cp "chronologie-1080/$lab/decoder_gap.py" "$lab/"
python3 "$(dirname "$0")/prepare_pair.py" "$lab/media.py"
bash "$lab/device.sh" "$PAIR_A_APK" "$PAIR_A_APK" cycles
