"""Ajouter le diagnostic dans une copie privée locale du Worker, sans publier."""
from hashlib import sha256
from pathlib import Path
import argparse

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("export", type=Path)
parser.add_argument("destination", type=Path)
args = parser.parse_args()
here = Path(__file__).parent
files = {p.name: p.read_bytes() for p in args.export.glob("*.js") if p.is_file() and not p.is_symlink()}
admin = "novatube4k-panel-admin.js"
if (sha256(files.get(admin, b"")).hexdigest() != "b3eca574d1762ec62d059bed4b9cef4ad9c90d035fec084edd8296755b7fd14a"
        or "diagnostic.js" in files or "emotiontv-main.js" not in files):
    raise SystemExit("Assemblage inattendu. Réexaminer la version active.")
for name in [admin, "diagnostic.js"]:
    files[name] = (here / name).read_bytes()
args.destination.mkdir(mode=0o700, exist_ok=False)
for name, data in files.items():
    (args.destination / name).write_bytes(data)
