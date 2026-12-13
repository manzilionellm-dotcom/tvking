"""Promote a previously verified signed APK, preserving both numbered versions."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from urllib.parse import quote

REPO = os.environ["GITHUB_REPOSITORY"]
FINAL_SHA = os.environ["FINAL_SHA"]
PREVIOUS_SHA = "846698f00ca56dc4238403e52abdf32847aa22a0ca29ff13eb3a8d008a74cf8a"
TAG = "novatube-max-direct"
BASE = f"repos/{REPO}/releases"
STABLE = "NOVATUBE-MAX.apk"
ARCHIVE = "NOVATUBE-MAX-1.0.9.apk"
VERSION = "NOVATUBE-MAX-1.0.11.apk"
STAGED = "NOVATUBE-MAX-1.0.11.staging.apk"
ROLLBACK = "NOVATUBE-MAX-1.0.9.previous-stable.apk"
SHORT_URL = "https://novatube.zuno8k.com/max.apk"
PROPAGATION_TIMEOUT = 240
RETRY_DELAYS = (4, 8, 15, 25, 40)
SCRIPT_STARTED = time.monotonic()
if os.environ.get("GITHUB_ACTIONS") == "true" and "NOVATUBE_JOB_STARTED_EPOCH" not in os.environ:
    raise RuntimeError("Origine temporelle du job absente : publication refusée.")
JOB_ELAPSED = max(0, time.time() - float(os.environ.get("NOVATUBE_JOB_STARTED_EPOCH", time.time())))
PUBLISH_DEADLINE = SCRIPT_STARTED + max(0, 15 * 60 - JOB_ELAPSED)
HARD_DEADLINE = SCRIPT_STARTED + max(0, 22 * 60 - JOB_ELAPSED)
ACTIVE_DEADLINE = PUBLISH_DEADLINE
ROLLBACK_BUDGET = 7 * 60
WORK = Path("release-check")
WORK.mkdir(exist_ok=True)
SAFE_HEADERS = {
    "date", "age", "cache-control", "expires", "etag", "last-modified",
    "content-length", "content-type", "x-cache", "x-cache-hits",
}


def gh(*arguments):
    # Le job accorde 25 minutes ; la publication ne peut pas consommer la
    # réserve de restauration. Les mutations API sont elles aussi bornées.
    remaining = ACTIVE_DEADLINE - time.monotonic()
    if remaining <= 0:
        raise RuntimeError("Budget des opérations GitHub épuisé.")
    command_limit = 120 if arguments[:2] == ("release", "upload") else 30
    return subprocess.check_output(["gh", *arguments], text=True,
                                   timeout=min(command_limit, remaining))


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


def canonical_url(name):
    # Un browser_download_url périmé après renommage ne doit pas piloter le test.
    return f"https://github.com/{REPO}/releases/download/{quote(TAG, safe='')}/{quote(name, safe='')}"


def filtered_headers(output):
    """Ne conserve jamais Location ni les paramètres signés des redirections."""
    responses = []
    for line in output.splitlines():
        status = re.match(r"^HTTP/\S+\s+(\d{3})(?:\s|$)", line)
        if status:
            responses.append({"status": int(status.group(1)), "headers": {}})
        elif responses and ":" in line:
            key, value = line.split(":", 1)
            if key.strip().lower() in SAFE_HEADERS:
                value = re.sub(r"https?://\S+", "[url-expurgee]", value.strip(), flags=re.I)
                responses[-1]["headers"][key.strip().lower()] = value[:512]
    return responses


def verify_download(entry, sha, *, expected_name=None, short=False,
                    deadline=None, stale_sha=None, phase="verify"):
    name = "downloader.apk" if short else (expected_name or entry["name"])
    url = SHORT_URL if short else canonical_url(name)
    destination = WORK / name
    started = time.monotonic()
    deadline = min(started + PROPAGATION_TIMEOUT if deadline is None else deadline,
                   ACTIVE_DEADLINE)
    attempt = 0
    last_digest = None
    while time.monotonic() < deadline:
        attempt += 1
        limit = min(90, deadline - time.monotonic())
        if limit <= 0:
            break
        # Seul le corps temporaire touche le disque. Les en-têtes bruts restent
        # en mémoire, sont filtrés puis jetés ; jamais d'URL signée en artefact.
        with tempfile.TemporaryDirectory(prefix="download-", dir=WORK) as temporary:
            body = Path(temporary) / "payload.apk"
            command = [
                "curl", "--disable", "--fail", "--silent", "--show-error", "--location",
                "--max-redirs", "10", "--proto", "=https", "--proto-redir", "=https",
                "--connect-timeout", f"{min(15, limit):.3f}", "--max-time", f"{limit:.3f}",
                "--dump-header", "-", "--output", str(body),
                "--write-out", "\nNOVATUBE_HTTP_CODE:%{http_code}\n", url,
            ]
            # --disable ignore .curlrc : GET ordinaire, sans token, en-tête
            # spécial ou paramètre anticache. stdout/stderr ne sont pas imprimés.
            try:
                result = subprocess.run(command, capture_output=True, text=True,
                                        errors="replace", timeout=limit + 1)
                returncode, output = result.returncode, result.stdout
            except subprocess.TimeoutExpired as error:
                returncode, output = 28, error.stdout or ""
                if isinstance(output, bytes):
                    output = output.decode("utf-8", errors="replace")
            status_match = re.search(r"\nNOVATUBE_HTTP_CODE:(\d{3})\s*\Z", output)
            status = int(status_match.group(1)) if status_match else 0
            last_digest = None
            size = body.stat().st_size if body.exists() else 0
            if body.exists():
                with body.open("rb") as stream:
                    last_digest = hashlib.file_digest(stream, "sha256").hexdigest()
            diagnostic = {
                "at_utc": datetime.now(timezone.utc).isoformat(),
                "phase": phase, "name": name, "attempt": attempt,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "curl_returncode": returncode, "http_status": status,
                "size_bytes": size, "expected_sha256": sha, "received_sha256": last_digest,
                "responses": filtered_headers(output),
            }
            with (WORK / "download-diagnostics.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps(diagnostic, ensure_ascii=False) + "\n")
            if returncode == 0 and status == 200:
                if last_digest == sha:
                    os.replace(body, destination)
                    return destination
                # Une ancienne version connue peut être encore propagée.
                # Une réponse complète inconnue reste un véritable échec.
                if stale_sha is None or last_digest != stale_sha:
                    raise RuntimeError(f"{phase}: SHA public inattendu pour {name}: {last_digest}")
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(RETRY_DELAYS[min(attempt - 1, len(RETRY_DELAYS) - 1)], remaining))
    raise RuntimeError(f"{phase}: délai de propagation épuisé pour {name}; dernier SHA {last_digest}")


def verify_public_alias(entry, sha, stale_sha, phase):
    # Un budget GLOBAL couvre les trois lectures, et laisse un budget distinct
    # au rollback. Les deux GET canoniques encadrent le lien court réel.
    deadline = min(time.monotonic() + PROPAGATION_TIMEOUT, ACTIVE_DEADLINE)
    for short, suffix in ((False, "canonical"), (True, "downloader"), (False, "final-canonical")):
        current = known(STABLE, sha)
        if not current or current["id"] != entry["id"]:
            raise RuntimeError("L'identité de l'alias stable a changé.")
        verify_download(current, sha, expected_name=STABLE, short=short,
                        deadline=deadline, stale_sha=stale_sha, phase=f"{phase}-{suffix}")
    current = known(STABLE, sha)
    if not current or current["id"] != entry["id"]:
        raise RuntimeError("L'alias stable a changé pendant son contrôle public.")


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
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        # A dropped response can arrive after the API committed the change.
        current = known(name, sha)
        if not current or current["id"] != entry["id"]:
            raise
    current = known(name, sha)
    if not current or current["id"] != entry["id"]:
        raise RuntimeError(f"Échec du renommage public vers {name}.")
    return current


def promote():
    global ACTIVE_DEADLINE
    ACTIVE_DEADLINE = min(PUBLISH_DEADLINE, HARD_DEADLINE)
    stable = assets().get(STABLE)
    rollback = known(ROLLBACK, PREVIOUS_SHA)
    archive = known(ARCHIVE, PREVIOUS_SHA)
    if stable and stable["state"] == "uploaded" and stable.get("digest") == f"sha256:{PREVIOUS_SHA}":
        previous_file = verify_download(stable, PREVIOUS_SHA, expected_name=STABLE,
                                        stale_sha=FINAL_SHA, phase="before-promotion")
        archive = ensure_copy(ARCHIVE, PREVIOUS_SHA, previous_file)
    elif not stable and (not rollback or not archive):
        raise RuntimeError("L'alias stable est absent et la sauvegarde de la promotion n'est pas identifiable.")
    elif stable and (stable["state"] != "uploaded" or stable.get("digest") != f"sha256:{FINAL_SHA}"):
        raise RuntimeError("L'alias stable contient une autre version. Publication interrompue.")
    if not archive:
        raise RuntimeError("Archive 1.0.9 introuvable.")
    archive_file = verify_download(archive, PREVIOUS_SHA, expected_name=ARCHIVE)
    final = ensure_copy(VERSION, FINAL_SHA, Path("signed.apk"))
    verify_download(final, FINAL_SHA, expected_name=VERSION)
    already_promoted = stable and stable.get("digest") == f"sha256:{FINAL_SHA}"
    staged = None if already_promoted else ensure_copy(STAGED, FINAL_SHA, Path("signed.apk"))
    if not already_promoted and stable and rollback:
        raise RuntimeError("Deux copies de l'ancien alias sont présentes avant la promotion.")
    promoted_id = stable["id"] if already_promoted else staged["id"]
    try:
        if not already_promoted:
            if stable:
                rollback = rename(stable, ROLLBACK, PREVIOUS_SHA)
            stable = rename(staged, STABLE, FINAL_SHA)
        verify_public_alias(stable, FINAL_SHA, PREVIOUS_SHA, "promotion")
    except Exception as promotion_error:
        # La réserve reste disponible même si la publication a épuisé son
        # budget, sans attendre la terminaison forcée du workflow à 25 min.
        ACTIVE_DEADLINE = min(HARD_DEADLINE, time.monotonic() + ROLLBACK_BUDGET)
        try:
            current = assets().get(STABLE)
            if current and current["state"] == "uploaded" and current.get("digest") == f"sha256:{PREVIOUS_SHA}":
                restored = current
            else:
                if current and (current["id"] != promoted_id or current["state"] != "uploaded"
                                or current.get("digest") != f"sha256:{FINAL_SHA}"):
                    raise RuntimeError("Alias changé par ailleurs : restauration refusée sans le modifier.")
                # Une reprise d'une promotion déjà terminée peut ne plus avoir
                # de sauvegarde temporaire. L'archive numérotée reste disponible.
                if rollback is None:
                    rollback = ensure_copy(ROLLBACK, PREVIOUS_SHA, archive_file)
                if current:
                    rename(current, STAGED, FINAL_SHA)
                restored = rename(rollback, STABLE, PREVIOUS_SHA)
            verify_public_alias(restored, PREVIOUS_SHA, FINAL_SHA, "rollback")
        except Exception as rollback_error:
            raise RuntimeError(
                f"Publication échouée ({promotion_error}); "
                f"restauration publique non vérifiée ({rollback_error})."
            ) from promotion_error
        raise
    if rollback:
        remaining = known(ROLLBACK, PREVIOUS_SHA)
        if remaining and remaining["id"] == rollback["id"]:
            # Canonique + lien court + dernier GET canonique ont tous réussi.
            gh("api", "--method", "DELETE", f"{BASE}/assets/{remaining['id']}")
    return canonical_url(STABLE)


if __name__ == "__main__":
    url = promote()
    print(f"GET vérifié sur {SHORT_URL} et {url}, SHA-256 {FINAL_SHA}")
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(f"NOVATUBE MAX 1.0.11 pour Downloader : {url}\n\nSHA-256 : {FINAL_SHA}\n")
