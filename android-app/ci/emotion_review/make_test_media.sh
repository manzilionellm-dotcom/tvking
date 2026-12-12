#!/usr/bin/env bash
# Mires créées pour cette revue, sans chaîne ni film provenant d'un fournisseur.
# Les URL de boucle locale restent dans les preuves CI et ne sont jamais
# ajoutées aux sources ou aux données de l'application distribuée.
set -euo pipefail
out="${1:?dossier de mires requis}"
mkdir -p "$out"
ffmpeg -hide_banner -loglevel error -y \
  -f lavfi -i 'testsrc2=size=640x360:rate=25' \
  -f lavfi -i 'sine=frequency=440:sample_rate=48000' \
  -t 30 -c:v libx264 -preset ultrafast -pix_fmt yuv420p -g 25 \
  -c:a aac -b:a 64k -movflags +faststart "$out/film.mp4"
# L'aperçu TV démarre avant les sondages UI. Garder une mire vivante assez
# longtemps pour observer le mouvement après navigation, sans réencoder.
ffmpeg -hide_banner -loglevel error -y -stream_loop 5 -i "$out/film.mp4" \
  -t 180 -c copy -f mpegts "$out/direct.ts"
cp "$out/direct.ts" "$out/sports.ts"
cp "$out/film.mp4" "$out/episode.mp4"
cat > "$out/emotion-authorized.m3u" <<'M3U'
#EXTM3U
#EXTINF:-1 tvg-id="emotion.qa.direct" group-title="Emotion QA Live",Emotion QA Direct
http://127.0.0.1:18472/direct.ts
#EXTINF:-1 tvg-id="emotion.qa.sports" group-title="Emotion QA Sports group",Emotion QA Sports
http://127.0.0.1:18472/sports.ts
#EXTINF:-1 group-title="Movies",Emotion QA Film
http://127.0.0.1:18472/film.mp4
#EXTINF:-1 group-title="TV Series",Emotion QA Serie S01E01
http://127.0.0.1:18472/episode.mp4
M3U
# Source séparée, importée seulement après les quatre lectures normales.
# Les fixtures et volumes du benchmark ne sont pas modifiés par ce scénario.
cat > "$out/emotion-preview-error.m3u" <<'M3U'
#EXTM3U
#EXTINF:-1 tvg-id="emotion.qa.preview.error" group-title="Emotion QA Preview",Emotion QA Error
http://127.0.0.1:18472/preview-unavailable.ts
#EXTINF:-1 tvg-id="emotion.qa.preview.recovery" group-title="Emotion QA Preview",Emotion QA Recovery
http://127.0.0.1:18472/direct.ts?preview_recovery=1
M3U
# Source rétablie seulement par le test (503 réel avant) : échec puis reprise.
cat > "$out/emotion-flaky.m3u" <<'M3U'
#EXTM3U
#EXTINF:-1 tvg-id="emotion.qa.flaky.direct" group-title="Emotion QA Reprise",Emotion QA Reprise Direct
http://127.0.0.1:18472/direct.ts?flaky=1
#EXTINF:-1 tvg-id="emotion.qa.flaky.sports" group-title="Emotion QA Reprise",Emotion QA Reprise Sports
http://127.0.0.1:18472/sports.ts?flaky=1
M3U
# Grande liste fictive (3 000 chaînes, mires locales) servie lentement pour
# la vidéo « nouvelle liste lente » : vraie progression, vrai compte.
python3 - "$out/emotion-demo-3000.m3u" <<'PY'
import sys
lines = ["#EXTM3U"]
for i in range(1, 3001):
    group = f"Emotion QA Groupe {1 + (i - 1) // 250:02d}"
    lines.append(f'#EXTINF:-1 tvg-id="emotion.qa.demo.{i}" group-title="{group}",Emotion QA Démo {i:04d}')
    lines.append(f"http://127.0.0.1:18472/direct.ts?demo={i}")
open(sys.argv[1], "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY
