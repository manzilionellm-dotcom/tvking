"""Contrôle tactile de la publication automatique et du son depuis les vidéos récentes Android."""
import argparse
import csv
import io
import contextlib
import functools
import http.server
import json
import re
import subprocess
import sys
import tempfile
import threading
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

PORT = 18471
ORIGIN = f"http://127.0.0.1:{PORT}"
PACKAGE = "com.sevenmotion.novatube.tv.qa.audio"
PICKER_CLIENT = "test.qa.gallerypick"
READER = "test.qa.galleryaudio"


@contextlib.contextmanager
def local_channel():
    """Un seul direct H.264/AAC généré sur le runner, à la vitesse de la chaîne."""
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        (root / "channels.m3u").write_text(
            '#EXTM3U\n#EXTINF:-1 tvg-id="qa.phone" group-title="Test",Mire locale\n'
            + ORIGIN + "/live.m3u8\n")
        process = subprocess.Popen([
            "ffmpeg", "-nostdin", "-v", "error", "-re", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-c:v", "libx264", "-threads", "2",
            "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-b:v", "800k", "-g", "50", "-keyint_min", "50",
            "-sc_threshold", "0", "-c:a", "aac", "-ac", "2", "-b:a", "128k", "-f", "hls", "-hls_time", "2",
            "-hls_list_size", "8", "-hls_flags", "delete_segments+temp_file+independent_segments",
            "-hls_segment_filename", str(root / "live-%08d.ts"), str(root / "live.m3u8")])
        server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT),
            functools.partial(http.server.SimpleHTTPRequestHandler, directory=work))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        try:
            deadline = time.monotonic() + 40
            while len(list(root.glob("*.ts"))) < 3:
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("Échec du générateur de chaîne HLS")
                time.sleep(.2)
            thread.start()
            yield
        finally:
            if thread.is_alive():
                server.shutdown()
                thread.join()
            server.server_close()
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--sha256", required=True)
    opts = parser.parse_args()
    opts.out.mkdir(exist_ok=True, parents=True)
    device = Device(opts.serial)
    ui = Scenario(opts.out, opts.serial, package=PACKAGE)
    report = {"status": "incomplete", "package": PACKAGE, "apk_sha256": opts.sha256, "manual_export": False}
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
        with local_channel():
            device.shell("am", "start", "-W", "-n", component)
            play_fixture(ui, device)
            report["live_motion"] = ui.report["local_playback_motion"]
            before = set(device.rows())
            report["touch_record"] = phone_control(ui, "REC", "10-tap-record")
            if not report["touch_record"]:
                raise RuntimeError("Le bouton REC ne figure pas dans la barre du lecteur")
            active = phone_control(ui, "Stop", "10b-recording-active", tap=False, timeout=10)
            if not active:
                # Si le premier tap survient au moment exact de la fermeture du menu, réessayer
                # uniquement après avoir revu la commande REC (un enregistrement actif affiche Stop).
                report["second_touch_record"] = phone_control(ui, "REC", "10c-second-tap-record", timeout=5)
                active = phone_control(ui, "Stop", "10d-recording-active", tap=False, timeout=12)
            if not active:
                raise RuntimeError("Le lecteur n’a pas montré la commande Stop après le tap sur REC")
            report["active_recording"] = active
            time.sleep(18)
            report["touch_stop"] = phone_control(ui, "Stop", "11-tap-stop")
            if not report["touch_stop"]:
                raise RuntimeError("La commande Stop du lecteur actif n’a pas pu être touchée")
            row = wait_for_new_movie(device, before, PACKAGE, "Movies/NOVATUBE", 90)
            if row["mime_type"] != "video/mp4" or not row["name"].startswith("NOVATUBE_"):
                raise RuntimeError("Nom ou format de vidéo publié inattendu : " + str(row))
            report["media_store"] = row
            movie = opts.out / "phone-camera.mp4"
            digest = device.export(row, movie)
            report["sha256"] = digest
            measured = report["file_decode"] = measure_file(movie, opts.out, "A", audio_tone)
            duration = float(measured["probe"]["format"].get("duration", 0))
            if measured.get("status") != "passed" or not 11 <= duration <= 45:
                raise RuntimeError("Flux du MP4 produit invalide ou durée inattendue")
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
        (opts.out / "phone-gallery.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")

if __name__ == "__main__":
    main()
