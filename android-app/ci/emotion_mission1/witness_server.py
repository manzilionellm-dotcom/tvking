#!/usr/bin/env python3
"""Mires locales fabriquées pour Emotion ; aucun flux externe n'est consulté.

Ce module ne contient que le générateur et les palettes réutilisées par le
détecteur. La politique de connexion appartient à mission_media.py. Aucun
compte ou plafond fournisseur n'est simulé par ce générateur.
"""

import json
import subprocess

PALETTES = {
    "A": [(230, 30, 30), (30, 220, 30), (30, 30, 230), (230, 220, 30)],
    "B": [(30, 220, 220), (220, 30, 220), (230, 220, 30), (30, 30, 230)],
}


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def generate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    # Les quatre blocs colorés identifient la chaîne ; le centre est animé.
    # Une vieille image de B ne peut donc pas valider le démarrage de A.
    locations = [(32, 18), (512, 18), (32, 288), (512, 288)]
    for channel, palette in PALETTES.items():
        target = directory / (channel + ".mp4")
        filters = ["testsrc2=size=640x360:rate=25"]
        for (x, y), rgb in zip(locations, palette):
            color = "0x" + "".join(f"{v:02x}" for v in rgb)
            filters.append(f"drawbox=x={x}:y={y}:w=96:h=54:color={color}:t=fill")
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
               "-f", "lavfi", "-i", ",".join(filters), "-f", "lavfi", "-i",
               f"sine=frequency={330 if channel == 'A' else 440}:sample_rate=48000", "-t", "12", "-c:v",
               "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
               "-g", "25", "-c:a", "aac", "-b:a", "64k", "-movflags",
               "+faststart", str(target)]
        completed = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if completed.returncode:
            raise RuntimeError("synthetic_media_generation_failed")
    write_json(directory / "fixture-metadata.json", {
        "origin": "Generated locally with FFmpeg testsrc2 and sine; no external media",
        "size": [640, 360], "fps": 25, "video": "H264", "audio": "AAC 48kHz",
        "audioFrequencyHz": {"A": 330, "B": 440},
        "durationPerLoopSeconds": 12, "palettes": PALETTES,
        "providerConnectionLimit": "not_simulated",
    })


