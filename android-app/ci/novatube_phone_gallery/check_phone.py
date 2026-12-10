"""Contrôle tactile de la publication automatique et du son depuis les vidéos récentes Android."""
import argparse
import csv
import io
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageOps

CI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CI / "novatube_play_review"))
sys.path.insert(0, str(CI / "novatube_tv"))
from record_review import Scenario
from verify_local_recording import Device, MEDIA, audio_tone, wait_for_new_movie
from gallery_audio_probe import measure_file

from phone_fixtures import local_channel, KINDS, ORIGIN
PACKAGE = "com.sevenmotion.novatube.tv"
PICKER_CLIENT = "test.qa.gallerypick"
READER = "test.qa.galleryaudio"


class PhoneScenario(Scenario):
    def adb(self, *args, timeout=20, binary=False):
        if args[:2] != ("exec-out", "screencap"):
            return super().adb(*args, timeout=timeout, binary=binary)
        # Le compositeur de l'émulateur a déjà dépassé 20 s sur des premiers
        # rendus. Réessayer uniquement cette lecture, jamais un geste utilisateur.
        for attempt in range(3):
            try:
                return super().adb(*args, timeout=max(timeout, 40), binary=binary)
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
                if attempt == 2:
                    raise
                time.sleep(1)


def touch(ui, point):
    ui.adb("shell", "input", "tap", *map(str, point))
    time.sleep(.35)


def phone_control(ui, label, name, tap=True, timeout=16):
    # Le menu disparaît après quelques secondes. Lire la bande de libellés, puis toucher
    # immédiatement l'icône verticale associée dans la même frame, sans nouvelle capture.
    deadline = time.monotonic() + timeout
    next_reveal = 0.0
    while time.monotonic() < deadline:
        shot = ui.screenshot("control-image")
        with Image.open(shot) as image:
            left, top = image.width // 6, round(image.height * .855)
            region = image.convert("L").crop((left, top, image.width * 5 // 6, round(image.height * .945)))
            region = ImageOps.autocontrast(region).point(lambda value: 255 if value > 128 else 0)
            encoded = io.BytesIO()
            region.save(encoded, format="PNG")
        ocr = subprocess.check_output(["tesseract", "stdin", "stdout", "--psm", "11", "tsv"],
                                      input=encoded.getvalue(), stderr=subprocess.DEVNULL, timeout=5)
        items = [item for item in csv.DictReader(io.StringIO(ocr.decode()), delimiter="\t") if item.get("text")]
        visible = any(item["text"].lower() in {"guide", "hardware", "favorite", "favori"} for item in items)
        # Le rejet/chargement peut être transitoire. Conserver la première capture
        # de chaque libellé effectivement observé, sans fabriquer une transition.
        labels = {item["text"].lower().strip(".,:…") for item in items}
        for state, words in (("starting", {"starting", "preparation", "préparation"}),
                             ("retry", {"retry", "réessayer", "reessayer"})):
            if labels & words:
                evidence = ui.out / ("record-state-" + state + ".png")
                if not evidence.exists():
                    evidence.write_bytes(shot.read_bytes())
        target = next((item for item in items if item["text"].lower().strip(".,:") == label.lower()), None)
        if target and visible:
            x = left + int(target["left"]) + int(target["width"]) // 2
            label_y = top + int(target["top"]) + int(target["height"]) // 2
            y = label_y - round(ui.height * .067)
            (ui.out / (name + ".png")).write_bytes(shot.read_bytes())
            if tap:
                ui.adb("shell", "input", "tap", str(x), str(y))
            return {"label": label, "x": x, "y": y, "screenshot": name + ".png"}
        if not visible and time.monotonic() >= next_reveal:
            touch(ui, (ui.width // 2, ui.height // 2))
            next_reveal = time.monotonic() + 2.4
        time.sleep(.15)
    return None


def play_fixture(ui, device):
    ui.allow_notifications()
    point = ui.lab_import_button()
    ui.screenshot("01-welcome")
    touch(ui, point)
    if not ui.find("source|url|http|file|fichier|link|m3u8", timeout=22):
        raise RuntimeError("Le formulaire M3U n’est pas à l’écran")
    # Sur téléphone le formulaire passe en portrait. Le champ M3U démarre sans focus.
    ui.screenshot("01b-formulaire")
    point = ui.find("url", bounds=(0, .13, 1, .62), timeout=12)
    if point is None:
        point = ui.accessibility_point(r"m3u\s+url|url\s+m3u", package=PACKAGE)
    if point is None:
        raise RuntimeError("Champ URL M3U du formulaire tactile introuvable")
    touch(ui, point)
    time.sleep(.6)
    ui.adb("shell", "input", "text", ORIGIN + "/channels.m3u")
    ui.screenshot("01c-lien-saisi")
    ui.key("KEYCODE_ENTER", 1)
    if not ui.lab_home(6):
        button = ui.find("load|charger|importer|import|save|enregistrer|connect", timeout=3)
        if button:
            touch(ui, button)
    if not ui.lab_home(35):
        raise RuntimeError("La liste M3U n’est pas arrivée sur l’accueil")
    ui.screenshot("02-home")
    ui.tap_word("live|direct", timeout=22)
    ui.tap_word("mire", bounds=(.12, 0, .75, 1), timeout=24)
    if not ui.find("cast", bounds=(.55, 0, 1, .30), timeout=3):
        # Sur les présentations à aperçu séparé, un second tap sur la même chaîne lance le plein écran.
        point = ui.find("mire", bounds=(.12, 0, .65, .85), timeout=1)
        if point:
            touch(ui, point)
    ui.local_pattern_motion()
    if PACKAGE not in device.shell("dumpsys", "activity", "activities").split("mResumedActivity:")[-1] and \
            PACKAGE not in device.shell("dumpsys", "window", "windows"):
        raise RuntimeError("Le téléphone a quitté le lecteur")


def json_result(device, package, name, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            info = json.loads(device.shell("run-as", package, "cat", f"files/{name}.json"))
            return info
        except (json.JSONDecodeError, subprocess.SubprocessError):
            time.sleep(.45)
    raise RuntimeError(f"Aucun résultat complet de {package} / {name}")


def gallery_thumbnail(ui, provider, out):
    """Identifie une vignette vidéo dans la grille système, sans ouvrir d’album."""
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            ui.adb("shell", "uiautomator", "dump", "/sdcard/phone-picker.xml", timeout=12)
            xml = ui.adb("shell", "cat", "/sdcard/phone-picker.xml")
            root = ElementTree.fromstring(xml)
        except (ElementTree.ParseError, subprocess.SubprocessError):
            continue
        (out / "recent-videos.xml").write_text(xml)
        nodes = [n.attrib for n in root.iter("node") if n.get("package") == provider]
        candidates = []
        for n in nodes:
            if n.get("visible-to-user") == "false":
                continue
            rid = n.get("resource-id", "").split("/")[-1]
            label = n.get("content-desc", "") + " " + n.get("text", "")
            if re.fullmatch("icon_thumbnail|item_thumbnail|media_thumbnail|thumbnail", rid):
                priority = 0
            elif re.search(r"(^|\b)video\b", label, re.I) and not re.search("select video|videos|albums|allow", label, re.I):
                priority = 1
            else:
                continue
            bounds = [int(i) for i in re.findall(r"\d+", n.get("bounds", ""))]
            if len(bounds) == 4 and bounds[2] - bounds[0] >= 55 and bounds[3] - bounds[1] >= 55:
                candidates.append((priority, bounds[1], bounds[0], bounds, rid, label))
        if candidates:
            _, _, _, (x0, y0, x1, y1), rid, label = min(candidates)
            return ((x0 + x1) // 2, (y0 + y1) // 2), {"resource": rid, "description": label.strip()}
        # Les versions Compose n'exposent pas toujours un identifiant par vignette.
        # Repérer la mire colorée dans l'écran réel du sélecteur. Aucun autre média n'a été importé.
        if nodes:
            path = ui.screenshot("recent-videos")
            with Image.open(path) as captured:
                small = captured.convert("RGB").resize((96, 96))
                colors = [(x, y) for y in range(10, 87) for x in range(2, 94)
                          if max(small.getpixel((x, y))) > 165
                          and max(small.getpixel((x, y))) - min(small.getpixel((x, y))) > 140]
                if len(colors) >= 70:
                    xs, ys = zip(*colors)
                    mx, my = sorted(xs)[len(xs)//2], sorted(ys)[len(ys)//2]
                    return (round((mx + .5)*captured.width/96), round((my + .5)*captured.height/96)), \
                           {"recognized_test_pattern_pixels": len(colors)}
        time.sleep(.3)
    raise RuntimeError("Aucune vignette de vidéo n’a pu être identifiée dans la grille récente du système")


def select_from_gallery(ui, device, out, digest):
    component = device.shell("cmd", "package", "resolve-activity", "--brief", "-a",
                             "android.provider.action.PICK_IMAGES", "-t", "video/mp4").splitlines()[-1]
    if "/" not in component or not any(k in component.lower() for k in ("photopicker", "providers.media")):
        raise RuntimeError("Sélecteur de photos Android introuvable : " + component)
    provider = component.split("/")[0]
    # Seul le sélecteur Android préinstallé peut constituer la preuve de visibilité.
    if "package:" + provider not in device.shell("pm", "list", "packages", "-s").splitlines():
        raise RuntimeError("Le sélecteur de photos résolu n’est pas un paquet système")
    device.shell("am", "start", "-W", "-n", PICKER_CLIENT + "/.Probe")
    point, matched = gallery_thumbnail(ui, provider, out)
    ui.screenshot("recent-videos")
    touch(ui, point)
    selection = json_result(device, PICKER_CLIENT, "selection", 30)
    if selection.get("sha256") != digest or selection.get("mime") != "video/mp4":
        raise RuntimeError(f"Les octets sélectionnés dans la galerie diffèrent du MP4 enregistré : {selection}")
    decoded = json_result(device, READER, "result", 40)
    if decoded.get("status") != "passed" or decoded.get("frequency_hz") != 440:
        raise RuntimeError(f"Le lecteur Android n'a pas reconnu la tonalité de la vidéo sélectionnée : {decoded}")
    return {"component": component, "entry": "recent grid; no album opened", "tile": matched,
            "tap": list(point), "selected": selection, "independent_android_decoder": decoded}


def measure_tail(movie, out, elapsed):
    # Le début peut être lisible alors que des fragments suivants sont perdus.
    # Contrôler aussi les images et le son des quatre dernières secondes publiques.
    start = str(max(0, elapsed - 4))
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", start, "-i", str(movie)]
    frames = subprocess.check_output(cmd + ["-map", "0:v:0", "-vf", "fps=2,scale=160:90",
                                     "-an", "-f", "framemd5", "-"], text=True, timeout=30)
    distinct = len({line.rsplit(",", 1)[-1].strip() for line in frames.splitlines()
                    if line and not line.startswith("#")})
    if distinct < 3:
        raise RuntimeError("Les dernières images enregistrées sont absentes ou figées")
    wav = out / "tail.wav"
    try:
        subprocess.run(cmd + ["-map", "0:a:0", "-vn", "-ac", "1", "-ar", "8000", str(wav)],
                       check=True, timeout=30)
        tone = audio_tone(wav, out / "tail.pcm", "A")
    finally:
        wav.unlink(missing_ok=True)
    return {"start_s": float(start), "distinct_video_frames": distinct, "audio": tone}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--fixture", choices=KINDS, required=True)
    opts = parser.parse_args()
    opts.out.mkdir(exist_ok=True, parents=True)
    device = Device(opts.serial)
    ui = PhoneScenario(opts.out, opts.serial, package=PACKAGE)
    report = {"status": "incomplete", "package": PACKAGE, "apk_sha256": opts.sha256, "manual_export": False, "fixture": opts.fixture}
    features = device.shell("pm", "list", "features").splitlines()
    report["device"] = {"android_api": device.shell("getprop", "ro.build.version.sdk"),
        "fingerprint": device.shell("getprop", "ro.build.fingerprint"),
        "touchscreen": "feature:android.hardware.touchscreen" in features,
        "leanback": "feature:android.software.leanback" in features}
    try:
        if not report["device"]["touchscreen"] or report["device"]["leanback"]:
            raise RuntimeError("Le matériel virtuel n’est pas un téléphone tactile")
        paths = device.shell("pm", "path", PACKAGE).splitlines()
        if len(paths) != 1 or device.shell("sha256sum", paths[0].removeprefix("package:")).split()[0] != opts.sha256:
            raise RuntimeError("APK du téléphone différent de l’artefact signé téléchargé")
        component = device.shell("cmd", "package", "resolve-activity", "--brief", "-a", "android.intent.action.MAIN",
                                  "-c", "android.intent.category.LAUNCHER", PACKAGE).splitlines()[-1]
        if not component.startswith(PACKAGE + "/"):
            raise RuntimeError("Lanceur téléphone absent")
        with local_channel(opts.fixture) as evidence:
            report["origin"] = evidence
            device.shell("am", "start", "-W", "-n", component)
            play_fixture(ui, device)
            report["live_motion"] = ui.report["local_playback_motion"]
            before = set(device.rows())
            report["touch_record"] = phone_control(ui, "REC", "10-tap-record")
            if not report["touch_record"]:
                raise RuntimeError("Le bouton REC ne figure pas dans la barre du lecteur")
            active = phone_control(ui, "Stop", "10b-recording-active", tap=False, timeout=10)
            if not active and (opts.out / "record-state-starting.png").exists():
                active = phone_control(ui, "Stop", "10b-recording-active", tap=False, timeout=20)
            if not active and not (opts.out / "record-state-retry.png").exists():
                # Si le premier tap survient au moment exact de la fermeture du menu, réessayer
                # uniquement après avoir revu la commande REC (un enregistrement actif affiche Stop).
                report["second_touch_record"] = phone_control(ui, "REC", "10c-second-tap-record", timeout=5)
                active = phone_control(ui, "Stop", "10d-recording-active", tap=False, timeout=12)
            if not active:
                report["new_public_rows_after_rec"] = [row for key, row in device.rows().items()
                                                       if key not in before and row["owner"] == PACKAGE]
                raise RuntimeError("Le lecteur n’a pas montré la commande Stop après le tap sur REC")
            report["active_recording"] = active
            activated_at = time.monotonic()
            time.sleep(18)
            report["touch_stop"] = phone_control(ui, "Stop", "11-tap-stop")
            if not report["touch_stop"]:
                raise RuntimeError("La commande Stop du lecteur actif n’a pas pu être touchée")
            # Décoder de l'UHD peut ralentir la capture ADB suffisamment pour que
            # la barre disparaisse entre la capture de Stop et le tap du pilote.
            # Un deuxième tap ne part que si l'application montre encore Stop.
            row = None
            try:
                row = wait_for_new_movie(device, before, PACKAGE, "DCIM/Camera", 12)
            except RuntimeError as err:
                if "Aucune vidéo publiée" not in str(err):
                    raise
            if row is None:
                still_active = phone_control(ui, "Stop", "12-recording-still-active", tap=False, timeout=16)
                if still_active:
                    # Fermer le menu automatiquement avant de le rouvrir ; les deux
                    # taps suivants sont chronométrés sur l'appareil, sans screencap entre eux.
                    time.sleep(8)
                    x, y = still_active["x"], still_active["y"]
                    ui.adb("shell", f"input tap {ui.width // 2} {ui.height // 2} && sleep 0.6 && input tap {x} {y}")
                    report["confirmed_active_then_touched_stop_again"] = {"x": x, "y": y}
                row = wait_for_new_movie(device, before, PACKAGE, "DCIM/Camera", 125)
            report["active_to_public_s"] = round(time.monotonic() - activated_at, 2)
            if row["mime_type"] != "video/mp4" or not row["name"].startswith("NOVATUBE_"):
                raise RuntimeError("Nom ou format de vidéo publié inattendu : " + str(row))
            report["media_store"] = row
            movie = opts.out / "phone-camera.mp4"
            digest = device.export(row, movie)
            report["sha256"] = digest
            measured = report["file_decode"] = measure_file(movie, opts.out, "A", audio_tone)
            duration = float(measured["probe"]["format"].get("duration", 0))
            if measured.get("status") != "passed" or not 11 <= duration <= max(45, report["active_to_public_s"] + 15):
                raise RuntimeError("Flux du MP4 produit invalide ou durée inattendue")
            report["tail_decode"] = measure_tail(movie, opts.out, duration)
        device.shell("am", "force-stop", PACKAGE)
        report["gallery"] = select_from_gallery(ui, device, opts.out, digest)
        if device.rows().get(row["id"]) != row:
            raise RuntimeError("Le fichier n’est pas resté public après la fermeture de l’app")
        report["status"] = "passed"
    except Exception as problem:
        report["error"] = str(problem)
        try:
            ui.screenshot("dernier-ecran")
        except Exception:
            pass
        raise
    finally:
        report["observed_transient_controls"] = [p.stem.removeprefix("record-state-")
                                                 for p in sorted(opts.out.glob("record-state-*.png"))]
        (opts.out / "phone-gallery.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")

if __name__ == "__main__":
    main()
