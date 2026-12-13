#!/usr/bin/env bash
# Mires locales. Les repères cyan et magenta distinguent l'image de la
# nouvelle chaîne de la dernière image encore à l'écran après une commande.
set -euo pipefail
out="$1"
for t in "direct 1280 720 25 cyan" "sports 1920 1080 30 magenta"; do
  read -r name w h fps color <<< "$t"
  ffmpeg -y -loglevel error -f lavfi -i "testsrc2=size=${w}x${h}:rate=$fps" \
    -f lavfi -i 'sine=frequency=440:sample_rate=48000' -t 12 \
    -vf "drawbox=x=iw*0.39:y=ih*0.39:w=iw*0.22:h=ih*0.22:color=$color:t=fill" \
    -c:v libx264 -preset ultrafast -crf 22 -pix_fmt yuv420p -g "$fps" -c:a aac -b:a 64k "$out/$name.mp4"
  loops=14
  duration=180
  if [[ "${EMOTION_EIGHT_STABILITY:-0}" == 1 && "$name" == sports ]]; then
    # Plus de 30 minutes de PTS continus, sans dépendance au réseau externe.
    loops=164
    duration=1980
  fi
  ffmpeg -y -loglevel error -stream_loop "$loops" -i "$out/$name.mp4" -t "$duration" -c copy -f mpegts "$out/$name.ts"
  ffprobe -v error -select_streams v:0 -show_entries stream=codec_name,width,height,avg_frame_rate,duration -of json "$out/$name.ts" > "$out/$name.json"
done
