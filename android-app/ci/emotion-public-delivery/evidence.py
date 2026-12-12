#!/usr/bin/env python3
"""Publier les seules preuves synthétiques dont les archives sont épinglées.

Chaque session conserve son chemin immuable : les liens d'un ancien rapport
ne doivent jamais désigner les chiffres d'une exécution ultérieure.
Les URL temporaires d'artifacts restent dans les variables du build.
"""
import base64
import hashlib
import io
import json
import os
import pathlib
import urllib.request
import zipfile

MAX_ARCHIVE_BYTES = 192 * 1024 * 1024
MAX_FILE_BYTES = 64 * 1024 * 1024
ALLOWED_TYPES = {".json", ".jsonl", ".csv", ".md", ".png", ".jpg", ".jpeg",
                 ".mp4", ".txt", ".wav", ".nut"}

config = json.loads(pathlib.Path("evidence-specs.json").read_text())
root = pathlib.Path("out/evidence")
root.mkdir(parents=True, exist_ok=True)
runs = {}
for spec in config["archives"]:
    run_id, profile = spec["run_id"], spec["profile"]
    assert type(run_id) is int and run_id > 0, "Invalid run identity"
    assert profile in {"phone", "tv"}, "Invalid device profile"
    expected = spec["archive_sha256"]
    assert len(expected) == 64 and all(c in "0123456789abcdef" for c in expected)
    with urllib.request.urlopen(os.environ[spec["environment_key"]], timeout=120) as response:
        data = response.read(MAX_ARCHIVE_BYTES + 1)
    assert len(data) <= MAX_ARCHIVE_BYTES, "Evidence archive exceeds bounded size"
    assert hashlib.sha256(data).hexdigest() == expected, "Evidence archive hash mismatch"
    archive = zipfile.ZipFile(io.BytesIO(data))
    assert archive.testzip() is None, "Evidence CRC failure"
    paths = []
    destination = root / ("run-" + str(run_id)) / profile
    for entry in archive.infolist():
        path = pathlib.PurePosixPath(entry.filename)
        assert not path.is_absolute() and ".." not in path.parts, "Invalid evidence path"
        if entry.is_dir():
            continue
        assert path.suffix.lower() in ALLOWED_TYPES, "Unexpected evidence type"
        assert entry.file_size <= MAX_FILE_BYTES, "Unexpected evidence size"
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        content = archive.read(entry)
        target.write_bytes(content)
        paths.append(str(path))
        if path.suffix.lower() == ".png":
            # Transport de l'image originale pour un lecteur sans accès disque.
            target.with_suffix(".png.json").write_text(json.dumps({
                "image_url": "data:image/png;base64," + base64.b64encode(content).decode()}))
    run = runs.setdefault(str(run_id), {"run_id": run_id, "base_path": "/evidence/run-" + str(run_id) + "/", "private_source_used": False,
        "media": "Local synthetic FFmpeg test patterns only", "platforms": {}})
    assert profile not in run["platforms"], "Duplicate evidence profile"
    run["platforms"][profile] = {"artifact_id": spec["artifact_id"],
        "archive_sha256": expected, "files": sorted(paths)}

default_run = str(config["default_run_id"])
assert default_run in runs and set(runs[default_run]["platforms"]) == {"phone", "tv"}
for run_id, manifest in runs.items():
    (root / ("run-" + run_id) / "index.json").write_text(json.dumps(manifest, indent=2) + "\n")

# L'index courant annonce explicitement la session retenue. Les rapports et
# vidéos sont cités avec leur chemin versionné pour rester vérifiables.
latest = {**runs[default_run], "default_run_id": int(default_run),
          "immutable_run_indexes": ["run-" + run + "/index.json" for run in sorted(runs)]}
(root / "index.json").write_text(json.dumps(latest, indent=2) + "\n")
print("SYNTHETIC_EVIDENCE_EXPORTED", json.dumps({
    run: {profile: len(value["files"]) for profile, value in data["platforms"].items()}
    for run, data in runs.items()}))
