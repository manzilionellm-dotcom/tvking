#!/usr/bin/env bash
# Apply only to the clean, assembled 7 MOTION Play tree. No signing or deployment.
set -euo pipefail
recipe="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "${1:?pass the path to the assembled mobile source tree}" && pwd)"
cd "$root"
[[ -f pubspec.yaml && -f lib/main.dart && -f lib/features/playlists/presentation/free_player_sources.dart ]]
[[ "$(git rev-parse HEAD)" == 37fdf3305c5de9d35e20fd6567df38008fc7a7ee ]]
for n in mark.png wordmark.png launcher.png coast.webp mountain.webp logo-pulse.png tv-banner.png decor-chemin-des-lanternes.webp decor-baie-tranquille.webp decor-petite-serre.webp tmdb-logo.png; do
  test -s "$recipe/assets/$n"
  if [[ -e "assets/emotion/$n" ]]; then echo "Emotion assets already exist" >&2; exit 1; fi
done
git apply --check "$recipe/phone-branding.patch"
git apply "$recipe/phone-branding.patch"
mkdir -p assets/emotion
for n in mark.png wordmark.png launcher.png coast.webp mountain.webp logo-pulse.png tv-banner.png decor-chemin-des-lanternes.webp decor-baie-tranquille.webp decor-petite-serre.webp tmdb-logo.png; do
  cp "$recipe/assets/$n" "assets/emotion/$n"
done
echo 'Visual review source prepared. Use PLAY_BUILD=true and EMOTION_BRAND=true. Nothing has been signed or published.'
