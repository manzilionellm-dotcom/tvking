#!/usr/bin/env bash
# Dans l'arbre mobile assemblé, avant les tests Play ou la création de l'AAB.
set -euo pipefail
recipe="$(cd "$(dirname "$0")" && pwd)"
git apply "$recipe/phone.patch"
python3 "$recipe/ads/prepare_ads.py" dart
git apply "$recipe/performance.patch"
git apply "$recipe/bootstrap-optional-diagnostics.patch"
git apply "$recipe/catalogue-scroll.patch"
git apply "$recipe/swipe-feed.patch"
git apply "$recipe/lab-startup.patch"
git apply "$recipe/lab-library-cast.patch"
git apply "$recipe/lab-keyboard.patch"
git apply "$recipe/lab-recording.patch"
git apply "$recipe/lab-favorites.patch"
git apply "$recipe/lab-vpn-picker.patch"
git apply "$recipe/lab-surface.patch"
git apply "$recipe/lab-replay-zone.patch"
git apply "$recipe/lab-m3u-archive.patch"
git apply "$recipe/lab-android7-pixelcopy.patch"
git apply "$recipe/lab-legacy-gallery-permission.patch"
git apply "$recipe/lab-live-rec-window.patch"
git apply "$recipe/lab-preload-abi.patch"
