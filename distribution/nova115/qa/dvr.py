"""Parcours sur APK de distribution. Nécessite l'émulateur vierge, isolé par run.sh."""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
import unicodedata

from PIL import Image, ImageOps

PKG = "com.sevenmotion.novatube.tv.dvr"
REC = f"/sdcard/Android/data/{PKG}/files/Recordings"
MEDIA = "content://media/external/video/media"
OUT = Path(sys.argv[1])
SERIAL = os.environ.get("ANDROID_SERIAL", "")
if not re.fullmatch("emulator-[0-9]+", SERIAL):
    raise SystemExit("Définir ANDROID_SERIAL pour le seul émulateur isolé.")
ADB = ["adb", "-s", SERIAL]
REPORT = {"package": PKG, "completed": False, "gallery": "non testée"}
OK, DOWN, LEFT, RIGHT, HOME = 23, 20, 21, 22, 3


def command(*args, check=True, data=None, timeout=100):
    return subprocess.run(args, check=check, input=data, capture_output=True, timeout=timeout).stdout


def shell(*args, check=True):
    return command(*ADB, "shell", shlex.join(map(str, args)), check=check).decode(errors="replace").strip()


def event(label, **fields):
    data = {"unix": round(time.time(), 3), "step": label, **fields}
    print(json.dumps(data, ensure_ascii=False))
    with (OUT / "trace.jsonl").open("a") as out:
        print(json.dumps(data, ensure_ascii=False), file=out)


def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def key(code, pause=.45):
    event("key", code=code)
    shell("input", "keyevent", code)
    time.sleep(pause)


def shot(name):
    data = command(*ADB, "exec-out", "screencap", "-p")
    frame = Image.open(io.BytesIO(data)).convert("RGB")
    (OUT / f"{name}.png").write_bytes(data)
    return frame


def read(frame):
    # Le programme Flutter peut ne publier aucun arbre UIAutomator.
    hi = ImageOps.invert(ImageOps.grayscale(frame)).resize((frame.width * 2, frame.height * 2))
    image = io.BytesIO()
    hi.save(image, format="PNG")
    for mode in ("11", "6"):
        tsv = command("tesseract", "stdin", "stdout", "--psm", mode, "tsv", data=image.getvalue())
        for row in csv.DictReader(io.StringIO(tsv.decode(errors="replace")), delimiter="\t"):
            word = "".join(c for c in unicodedata.normalize("NFKD", row["text"] or "").lower() if c.isalnum())
            if word:
                yield (word, int(row["left"]) // 2 + int(row["width"]) // 4,
                       int(row["top"]) // 2 + int(row["height"]) // 4)


def wait_screen(name, pattern, seconds=38):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        frame = shot(name)
        for word, x, y in read(frame):
            if re.fullmatch(pattern, word):
                event(name, match=word)
                return word, x, y
        time.sleep(1)
    raise RuntimeError("Écran non reconnu " + name)


def gets(regex, since=0):
    with (OUT / "http.csv").open() as f:
        return [r for r in csv.DictReader(f) if r.get("method") == "GET" and r.get("status") == "200"
                and float(r["unix"]) >= since and re.fullmatch(regex, r["path"])]


def full(frame):
    # La mire testsrc2 en couleur doit couvrir les DEUX moitiés de l'écran.
    # Dans l'aperçu, la moitié gauche contient le catalogue.
    small = frame.resize((80, 46))
    for start in (2, 42):
        pixels = [small.getpixel((x, y)) for x in range(start, start + 35) for y in range(6, 40)]
        if sum(max(p) - min(p) > 85 for p in pixels) < .44 * len(pixels):
            return False
    return True


def launch():
    path = shell("pm", "path", PKG).removeprefix("package:")
    installed = shell("sha256sum", path).split()[0]
    REPORT.update(apk_sha256=installed, android=shell("getprop", "ro.build.version.sdk"),
                  abi=shell("getprop", "ro.product.cpu.abi"), serial=SERIAL)
    require(installed == (OUT / "sha256.txt").read_text().strip(), "APK installé différent")
    a = "android.intent.action.MAIN"
    c = "android.intent.category.LEANBACK_LAUNCHER"
    component = shell("cmd", "package", "resolve-activity", "--brief", "-a", a, "-c", c, PKG).splitlines()[-1]
    require(component.startswith(PKG + "/"), "Activité Leanback introuvable")
    event("Démarrage", **REPORT)
    shell("am", "start", "-W", "-a", a, "-c", c, "-n", component)
    wait_screen("01-accueil", "m3u|m3v|xtream|welcome|bienvenue", 75)
    time.sleep(1)
    key(OK, 5)
    wait_screen("02-formulaire", "source|optional|paste|file|password|http", 80)
    time.sleep(3)
    for part in ["http://", "127.0.0.1", ":8080", "/n.m3u"]:
        shell("input", "text", part)
        time.sleep(1.3)
    time.sleep(5)
    shot("03-url")
    key(66, 6)
    if not gets("/n.m3u"):
        shot("03-entree")
        key(OK, 5)
    for _ in range(20):
        if gets("/n.m3u"):
            break
        time.sleep(1)
    require(gets("/n.m3u"), "La liste de test n'a pas été téléchargée")
    home = "live|direct|tonight|favorites|favourites|settings|playlists|favoris|movies|films|series"
    channel = "mire|demo|test"
    word, _, _ = wait_screen("04-import", home + "|" + channel, 75)
    if re.fullmatch(home, word):
        key(OK, 5)
        frame = shot("05-direct")
        words = list(read(frame))
        if not any(re.fullmatch(channel, w) for w, _, _ in words):
            # Repli réservé à l'accueil si le carrousel avait pris le focus.
            for word, x, y in words:
                if word in ("live", "direct") and x < frame.width * .32 and y < frame.height * .55:
                    event("Tuile Direct", x=x, y=y)
                    shell("input", "tap", x, y)
                    time.sleep(4)
                    break
    wait_screen("06-chaines", channel, 35)
    time.sleep(4)
    if not full(shot("07-apercu")):
        key(OK, 5)
    for attempt in range(23):
        if full(shot("08-plein-ecran")) and len(gets("/m[0-9]+[.]ts")) >= 2:
            event("Mire en plein écran")
            return
        if attempt == 9:
            rows = list(read(shot("08-controle")))
            if any(w in ("mire", "test") for w, _, _ in rows) and any(
                    w in ("search", "demo", "all", "rechercher") for w, _, _ in rows):
                key(OK, 2)
        time.sleep(1)
    raise RuntimeError("Mire HLS non vérifiée en plein écran")


def now():
    return int(shell("date", "+%s"))


def schedule():
    time.sleep(7)
    key(OK)
    key(RIGHT, .75)
    shot("09-selection-dvr")
    key(OK, 1)
    wait_screen("10-programmer", "schedule|programmer|recordings|enregistrements|recording", 12)
    # Éviter la bascule de minute entre la lecture de l'heure et l'ouverture du calendrier.
    if now() % 60 >= 50:
        time.sleep(61 - now() % 60)
    start, hour, minute = map(int, shell("date", "+%s-%H-%M").split("-"))
    target = (start // 60 + 2) * 60
    REPORT.update(opened_at=start, target_unix=target, duration_minutes=15)
    key(OK, 1.5)
    wait_screen("11-calendrier", "hour|heure|minute|minutes|duration|duree|january|february|march|april|may|june|july|august|september|october|november|december", 14)
    REPORT["calendar"] = True
    # Valeur initiale HH:MM + 5 min, champs jour, heure et minute indépendants.
    if hour == 23 and 55 <= minute <= 57:
        key(LEFT)
    key(OK)
    if 55 <= minute <= 57:
        key(LEFT)
    key(DOWN)
    for _ in range(3):
        key(LEFT)
    key(DOWN)
    key(LEFT)
    key(DOWN)
    shot("12-confirmation")
    key(OK, 3)
    shot("13-programme")
    for _ in range(9):
        alarms = shell("dumpsys", "alarm").splitlines()
        if any("novatube.dvr.WAKE" in row or "NovaDvrAlarm" in row for row in alarms):
            break
        time.sleep(1)
    lines = [row for row in alarms if PKG in row or "novatube.dvr.WAKE" in row or "NovaDvrAlarm" in row]
    (OUT / "alarm.txt").write_text("\n".join(lines))
    require(any("novatube.dvr.WAKE" in row or "NovaDvrAlarm" in row for row in lines),
            "Android n'a enregistré aucune alarme DVR")
    REPORT["alarm"] = True
    event("Alarme programmée", target=target, seconds_remaining=target - now())
    key(OK, 1)
    key(HOME, 3)
    shot("14-hors-lecteur")
    foreground = [row for row in shell("dumpsys", "window", "windows").splitlines()
                  if "mCurrentFocus" in row or "mFocusedApp" in row]
    if not foreground:
        foreground = [row for row in shell("dumpsys", "activity", "activities").splitlines()
                      if "topResumedActivity" in row or "mResumedActivity" in row]
    (OUT / "foreground.txt").write_text("\n".join(foreground))
    require(foreground and all(PKG not in row for row in foreground), "Sortie du lecteur non prouvée")
    require(target - now() > 5, "L'horaire est déjà trop proche")
    return target


def recording():
    files = [n for n in shell("ls", "-1", REC, check=False).splitlines() if re.fullmatch(r"DVR-[0-9]+\.ts", n)]
    require(len(files) <= 1, "Plusieurs fichiers pour une seule programmation")
    if not files:
        return "", 0
    file = REC + "/" + files[0]
    return file, int(shell("stat", "-c", "%s", file))


def probe(movie):
    info = json.loads(command("ffprobe", "-v", "error", "-show_entries",
                              "format=duration,format_name:stream=codec_name,width,height", "-of", "json", str(movie)))
    require(any(s.get("codec_name") == "h264" and s.get("width") == 480 and s.get("height") == 270
                for s in info["streams"]), "Image de la mire absente")
    require(any(s.get("codec_name") == "aac" for s in info["streams"]), "Piste AAC absente")
    command("ffmpeg", "-v", "error", "-xerror", "-i", str(movie), "-t", "1",
            "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-")
    return info


def verify_start(target):
    time.sleep(max(0, target - now() - 7))
    require(not recording()[0], "Fichier DVR créé avant le début programmé")
    REPORT["absent_before_start"] = True
    since = time.time()
    service = False
    first = None
    limit = time.monotonic() + 60
    while time.monotonic() < limit:
        at = now()
        services = shell("dumpsys", "activity", "services", PKG)
        if "NovaDvrService" in services and "isForeground=true" in services:
            service = True
            (OUT / "service.txt").write_text("\n".join(row for row in services.splitlines()
                if "NovaDvrService" in row or "isForeground=" in row))
        file, size = recording()
        if size:
            event("Fichier DVR", at=at, size=size, service=service)
            if first is None:
                first = (file, size, at)
                require(target - 1 <= at <= target + 40, "Démarrage hors créneau")
            elif file == first[0] and size > first[1] and at >= first[2] + 8 and service:
                sample = OUT / "mire.ts"
                sample.write_bytes(command(*ADB, "exec-out", "cat", file))
                hits = gets("/m[0-9]+[.]ts", since)
                require(len(hits) >= 2, "Flux local non servi durant l'enregistrement")
                REPORT.update(recording=True, first_bytes_unix=first[2], observed_delay_s=first[2] - target,
                              file=file, initial_size=first[1], final_sample_size=sample.stat().st_size,
                              sample_probe=probe(sample), service=service, segments=len(hits))
                event("Démarrage du DVR confirmé", delay=first[2] - target)
                return
        time.sleep(2)
    raise RuntimeError("Service DVR en premier plan et croissance du fichier vidéo non vérifiés")


def gallery(target):
    time.sleep(max(0, target + 900 - now()))
    deadline = time.monotonic() + 200
    while time.monotonic() < deadline:
        rows = shell("content", "query", "--uri", MEDIA, "--projection",
                     "_id:_size:is_pending:owner_package_name:relative_path:mime_type:_display_name")
        matches = [r for r in rows.splitlines() if f"owner_package_name={PKG}," in r and
                   "is_pending=0," in r and "mime_type=video/mp4," in r]
        if len(matches) == 1:
            line = matches[0]
            mid = re.search(r"_id=(\d+),", line).group(1)
            movie = OUT / "gallery.tmp"
            with movie.open("wb") as stream:
                subprocess.run([*ADB, "exec-out", "content", "read", "--uri", MEDIA + "/" + mid],
                               stdout=stream, timeout=120, check=True)
            try:
                require(movie.stat().st_size == int(re.search(r"_size=(\d+),", line).group(1)), "MP4 incomplet")
                info = probe(movie)
                require(870 <= float(info["format"]["duration"]) <= 930, "Durée du MP4 inattendue")
                with movie.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                REPORT.update(gallery={"row": line, "probe": info, "sha256": digest})
                event("Copie MP4 vérifiée dans MediaStore")
                return
            finally:
                movie.unlink(missing_ok=True)
        time.sleep(5)
    raise RuntimeError("Aucune copie unique dans MediaStore après la fin prévue")


if __name__ == "__main__":
    try:
        if "--gallery" in sys.argv:
            REPORT.update(json.loads((OUT / "result.json").read_text()))
            REPORT["completed"] = False
            require(REPORT.get("recording"), "Démarrage à vérifier d’abord")
            gallery(REPORT["target_unix"])
        else:
            launch()
            t = schedule()
            verify_start(t)
            if os.environ.get("WAIT_FOR_END") == "1":
                gallery(t)
        REPORT["completed"] = True
    except Exception as exc:
        REPORT["error"] = str(exc)
        try:
            shot("99-echec")
            logs = shell("logcat", "-d", "-t", "1800", check=False)
            (OUT / "diagnostic.txt").write_text("\n".join(
                line for line in logs.splitlines() if re.search("NovaDvr|FATAL EXCEPTION|AndroidRuntime|ForegroundServiceStartNotAllowed", line)))
        finally:
            raise
    finally:
        (OUT / "result.json").write_text(json.dumps(REPORT, ensure_ascii=False, indent=2))
        print(json.dumps(REPORT, ensure_ascii=False))
