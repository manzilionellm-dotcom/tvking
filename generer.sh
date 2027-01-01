#!/usr/bin/env bash
# Chaînes de démonstration VIRA TV, entièrement générées ici (aucun contenu tiers).
set -euo pipefail
F=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf; G=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf
mk(){ # nom titre sous-titre couleur accord durée
 local n=$1 t=$2 s=$3 c=$4 f1=$5 f2=$6 d=$7
 mkdir -p "$n"
 ffmpeg -v error -y -f lavfi -i "color=c=0x0b0a10:s=960x540:r=25:d=$d" \
  -f lavfi -i "aevalsrc='0.10*sin(2*PI*$f1*t)*(0.6+0.4*sin(2*PI*t/8))+0.07*sin(2*PI*$f2*t)*(0.6+0.4*cos(2*PI*t/6))':s=48000:d=$d" \
  -vf "drawbox=x='mod(t*60,1160)-200':y=430:w=200:h=6:color=$c@0.9:t=fill,drawbox=x=80:y=120:w=6:h=180:color=$c:t=fill,drawtext=fontfile=$F:text='VIRA TV':x=110:y=118:fontsize=64:fontcolor=white,drawtext=fontfile=$F:text='$t':x=110:y=200:fontsize=40:fontcolor=$c,drawtext=fontfile=$G:text='$s':x=110:y=262:fontsize=24:fontcolor=0xc9c4d8,drawtext=fontfile=$F:text='%{pts\:hms}':x=110:y=350:fontsize=44:fontcolor=white" \
  -c:v libx264 -profile:v main -preset veryfast -crf 30 -pix_fmt yuv420p -g 100 -keyint_min 100 -sc_threshold 0 -c:a aac -b:a 48k -ac 2 \
  -f hls -hls_time 4 -hls_playlist_type vod -hls_segment_filename "$n/%03d.ts" "$n/vod.m3u8"
 echo "$n $(ls $n/*.ts | wc -l) segments $(du -sh $n | cut -f1)"
}
mk direct1 "DÉMO EN DIRECT 1" "Flux de démonstration pour essayer la lecture et l’enregistrement" 0xa855f7 220 330 600 &
mk direct2 "DÉMO EN DIRECT 2" "Demo stream: try playback, favourites and recording" 0x22d3ee 196 294 300 &
mk direct3 "DÉMO EN DIRECT 3" "Aucun contenu tiers. No third-party content." 0xf59e0b 247 370 300 &
wait
ffmpeg -v error -y -i direct2/vod.m3u8 -t 90 -c copy -bsf:a aac_adtstoasc -movflags +faststart film1.mp4
ls -la film1.mp4; du -sh .
