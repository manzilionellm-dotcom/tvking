"""Promote a previously verified signed APK, preserving both numbered versions."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

REPO = os.environ["GITHUB_REPOSITORY"]
FINAL_SHA = os.environ["FINAL_SHA"]
PREVIOUS_SHA = "b99a2f61632dd03a612e45b77f523b1c8dfee195fac3142ef48e6ba76a817862"
TAG = "novatube-max-direct"
BASE = f"repos/{REPO}/releases"
STABLE = "NOVATUBE-MAX.apk"
ARCHIVE = "NOVATUBE-MAX-1.0.7.apk"
VERSION = "NOVATUBE-MAX-1.0.8.apk"
STAGED = "NOVATUBE-MAX-1.0.8.staging.apk"
ROLLBACK = "NOVATUBE-MAX-1.0.7.previous-stable.apk"
WORK = Path("release-check")
WORK.mkdir(exist_ok=True)


def gh(*arguments):
    return subprocess.check_output(["gh", *arguments], text=True)


def assets():
    release = json.loads(gh("api", f"{BASE}/tags/{TAG}"))
    if release["draft"] or release["prerelease"]:
        raise RuntimeError("La release publique attendue est indisponible.")
    listing = json.loads(gh("api", "--paginate", "--slurp", f"{BASE}/{release['id']}/assets?per_page=100"))
    return {entry["name"]: entry for page in listing for entry in page}


def known(name, sha):
    entry = assets().get(name)
    if entry and (entry["state"] != "uploaded" or entry.get("digest") != f"sha256:{sha}"):
        raise RuntimeError(f"Le fichier distant {name} porte une empreinte inattendue.")
    return entry


def verify_download(entry, sha):
    destination = WORK / entry["name"]
    # Download the stable URL without a token, as a Downloader client would.
    for attempt in range(6):
        result = subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                                 "--retry", "1", "--max-time", "90", "--output", str(destination),
                                 entry["browser_download_url"]])
        if result.returncode == 0:
            with destination.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == sha:
                    return destination
        if attempt != 5:
            time.sleep(4)
    raise RuntimeError(f"Le téléchargement public de {entry['name']} n'a pas passé la vérification.")


def ensure_copy(name, sha, source):
    entry = known(name, sha)
    if entry is None:
        upload = Path("release-upload") / name
        upload.parent.mkdir(exist_ok=True)
        if not upload.exists():
            os.link(source, upload)
        with upload.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
                raise RuntimeError(f"Copie de publication inattendue pour {name}.")
        gh("release", "upload", TAG, str(upload), "--repo", REPO)
        entry = known(name, sha)
    if entry is None:
        raise RuntimeError(f"Fichier absent après copie : {name}")
    return entry


def rename(entry, name, sha):
    if name in assets():
        raise RuntimeError(f"Nom de destination déjà occupé : {name}")
    try:
        gh("api", "--method", "PATCH", f"{BASE}/assets/{entry['id']}", "-f", f"name={name}")
    except subprocess.CalledProcessError:
        # A dropped response can arrive after the API committed the change.
        current = known(name, sha)
        if not current or current["id"] != entry["id"]:
            raise
    current = known(name, sha)
    if not current or current["id"] != entry["id"]:
        raise RuntimeError(f"Échec du renommage public vers {name}.")
    return current


def promote():
    stable = assets().get(STABLE)
    rollback = known(ROLLBACK, PREVIOUS_SHA)
    archive = known(ARCHIVE, PREVIOUS_SHA)
    if stable and stable["state"] == "uploaded" and stable.get("digest") == f"sha256:{PREVIOUS_SHA}":
        previous_file = verify_download(stable, PREVIOUS_SHA)
        archive = ensure_copy(ARCHIVE, PREVIOUS_SHA, previous_file)
    elif not stable and (not rollback or not archive):
        raise RuntimeError("L'alias stable est absent et la sauvegarde de la promotion n'est pas identifiable.")
    elif stable and stable.get("digest") != f"sha256:{FINAL_SHA}":
        raise RuntimeError("L'alias stable contient une autre version. Publication interrompue.")
    if not archive:
        raise RuntimeError("Archive 1.0.7 introuvable.")
    verify_download(archive, PREVIOUS_SHA)
    final = ensure_copy(VERSION, FINAL_SHA, Path("signed.apk"))
    verify_download(final, FINAL_SHA)
    if not stable or stable.get("digest") != f"sha256:{FINAL_SHA}":
        staged = ensure_copy(STAGED, FINAL_SHA, Path("signed.apk"))
        if stable:
            if rollback:
                raise RuntimeError("Deux copies de l'ancien alias sont présentes avant la promotion.")
            rollback = rename(stable, ROLLBACK, PREVIOUS_SHA)
        try:
            stable = rename(staged, STABLE, FINAL_SHA)
            verify_download(stable, FINAL_SHA)
        except Exception:
            state = assets()
            current = state.get(STABLE)
            if current and current["id"] == staged["id"] and current.get("digest") == f"sha256:{FINAL_SHA}":
                rename(current, STAGED, FINAL_SHA)
            if STABLE not in assets() and rollback:
                restored = rename(rollback, STABLE, PREVIOUS_SHA)
                verify_download(restored, PREVIOUS_SHA)
            raise
    else:
        verify_download(stable, FINAL_SHA)
    if rollback:
        remaining = known(ROLLBACK, PREVIOUS_SHA)
        if remaining and remaining["id"] == rollback["id"]:
            # The numbered 1.0.7 archive was verified before either rename.
            gh("api", "--method", "DELETE", f"{BASE}/assets/{remaining['id']}")
    return stable["browser_download_url"]


if __name__ == "__main__":
    url = promote()
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(f"NOVATUBE MAX 1.0.8 pour Downloader : {url}\n\nSHA-256 : {FINAL_SHA}\n")
