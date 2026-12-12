#!/usr/bin/env python3
"""Recopie une sélection bornée de preuves dans le journal du job CI.

Pourquoi : les artefacts CI restent la source complète, mais un relecteur qui
ne peut pas télécharger d'artefact (proxy, poste verrouillé) doit pouvoir
reconstituer les vidéos de lancement et les captures clés depuis le seul
journal. Chaque fichier est encadré par son nom, sa taille et son SHA-256 ;
le décodeur vérifie l'empreinte. Aucune donnée privée : l'émulateur est
jetable et n'utilise que des mires locales.

Format, une ligne par bloc de 3 000 caractères :
  EMOTION_EVIDENCE_BEGIN <profil>/<nom> <octets> <sha256>
  EVB <base64…>
  EMOTION_EVIDENCE_END <profil>/<nom>
"""
import base64
import hashlib
import io
import subprocess
import sys
import tempfile
from pathlib import Path

out = Path(sys.argv[1])
profile = sys.argv[2]
budget = int(sys.argv[3]) if len(sys.argv) > 3 else 15_000_000
spent = 0


def emit(name, data):
    global spent
    if spent + len(data) > budget:
        print(f"EMOTION_EVIDENCE_SKIPPED {profile}/{name} budget", flush=True)
        return
    spent += len(data)
    digest = hashlib.sha256(data).hexdigest()
    print(f"EMOTION_EVIDENCE_BEGIN {profile}/{name} {len(data)} {digest}", flush=True)
    encoded = base64.b64encode(data).decode()
    for start in range(0, len(encoded), 3000):
        print("EVB " + encoded[start:start + 3000])
    print(f"EMOTION_EVIDENCE_END {profile}/{name}", flush=True)


def image(path, width=1280):
    try:
        from PIL import Image
        with Image.open(path) as source:
            picture = source.convert("RGB")
            picture.thumbnail((width, width))
            buffer = io.BytesIO()
            picture.save(buffer, "JPEG", quality=78)
        emit(path.stem + ".jpg", buffer.getvalue())
    except Exception as error:  # une capture illisible ne masque pas les autres
        print(f"EMOTION_EVIDENCE_ERROR {profile}/{path.name} {error}", flush=True)


def video(path, sharp=False):
    # Parcours demandés : lisibles sur un téléphone (1280 px de large).
    width = 1280 if sharp else (854 if profile == "tv" else 480)
    crf = "27" if sharp else "30"
    with tempfile.TemporaryDirectory() as tmp:
        small = Path(tmp) / path.name
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
             "-vf", f"scale={width}:-2", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", crf, "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(small)],
            capture_output=True)
        if proc.returncode or not small.exists():
            print(f"EMOTION_EVIDENCE_ERROR {profile}/{path.name} ffmpeg", flush=True)
            return
        emit(path.name, small.read_bytes())


seen = set()


def each(pattern):
    for path in sorted(out.glob(pattern)):
        if path not in seen and path.is_file():
            seen.add(path)
            yield path


# Essai 8 : les parcours filmés d'abord (preuves demandées), puis les captures.
for path in each("parcours-*.mp4"):
    video(path, sharp=True)
for pattern in ("connexion-*.png", "mes-listes-*.png", "ajouter-une-liste*.png",
                "import-echec*.png", "import-reprise.png", "chaines-apercu-en-direct.png",
                "preview-error-before-retry.png", "10-*.png", "11-*.png"):
    for path in each(pattern):
        image(path)
for path in each("launch-*.mp4"):
    video(path)
for pattern in ("channels-phone-landscape.png", "channels-layout-*-preview.png",
                "accueil-cinema-*.png", "import-background-*.png",
                "07-preview-fullscreen-back.png", "04-import-authorized-list.png"):
    for path in each(pattern):
        image(path)
for path in list(each("*-failure.png"))[:8]:
    image(path, width=960)
for path in each("rotation-*.txt"):
    emit(path.name, path.read_bytes())
for name in ("report.json", "benchmark/benchmark.json"):
    path = out / name
    if path.is_file():
        emit(name.replace("/", "-"), path.read_bytes())
print(f"EMOTION_EVIDENCE_TOTAL {profile} {spent}", flush=True)
