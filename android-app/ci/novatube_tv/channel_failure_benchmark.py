#!/usr/bin/env python3
"""Measure rendered A/B frames, manual zaps and a selective HTTP outage.

Run on the already booted ADB test device. Default import uses public NovaTube
screens. For other players, load the printed playlist during --setup-wait and
open its first stream. OS activity launch times are measured separately.
"""
import argparse
import contextlib
import csv
import re
import xml.etree.ElementTree as ET
import functools
import http.server
import io
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from urllib.request import Request, urlopen
from urllib.parse import quote

from PIL import Image, ImageDraw

from read_display_capture import decode
from regional_live_source import encode

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "novatube_play_review"))
from record_review import Scenario

PORT = 18471
PLAYLIST = f"http://127.0.0.1:{PORT}/channels.m3u"
# These different EPG IDs collapse to "mire" in the historical name-only matcher.
TITLES = {"A": "BE: Mire HD", "B": "FR: Mire FHD"}


@contextlib.contextmanager
def fixture():
    lock = threading.Lock()
    evidence = {"blocked": None, "refused": 0, "delivered": {"A": 0, "B": 0}, "first_A_after_restore": None, "restored_at": None, "B_request_count": 0, "playlist_gets": {"manual": 0, "atlas": 0}}

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?", 1)[0].split("/")
            channel = path[1] if len(path) > 2 and path[1] in ("A", "B") else None
            with lock:
                if channel == "B" and self.headers.get("X-QA-Origin-Witness") != "1":
                    evidence["B_request_count"] += 1
                blocked = channel is not None and channel == evidence["blocked"]
                if blocked:
                    evidence["refused"] += 1
            if blocked:
                self.send_error(503, "Fixture channel temporarily unavailable")
                return
            super().do_GET()

        def log_request(self, code="-", size="-"):
            if code == 200 and self.path.split("?",1)[0] == "/channels.m3u":
                mode = "atlas" if self.path == "/channels.m3u?origin=atlas" else "manual"
                with lock:
                    evidence["playlist_gets"][mode] += 1
            parts = self.path.split("/")
            if code == 200 and len(parts) == 3 and parts[1] in ("A", "B") and parts[2].endswith(".ts"):
                with lock:
                    evidence["delivered"][parts[1]] += 1
                    if parts[1] == "A" and evidence["restored_at"] is not None and evidence["first_A_after_restore"] is None:
                        evidence["first_A_after_restore"] = time.monotonic() - evidence["restored_at"]

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        generators = []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(Handler, directory=tmp))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        try:
            lines = ["#EXTM3U"]
            for ch in ("A", "B"):
                (folder / ch).mkdir()
                generators.append(encode(ch, folder / ch))
                lines += [f'#EXTINF:-1 tvg-id="qa.{ch}",{TITLES[ch]}', f"http://127.0.0.1:{PORT}/{ch}/index.m3u8"]
            deadline = time.monotonic() + 90
            while any(len(list((folder / ch).glob("*.ts"))) < 3 for ch in ("A", "B")):
                if time.monotonic() >= deadline or any(proc.poll() is not None for proc in generators):
                    raise RuntimeError("HLS test channels failed to start")
                time.sleep(.2)
            (folder / "channels.m3u").write_text("\n".join(lines) + "\n")
            thread.start()
            yield evidence, lock
        finally:
            if thread.is_alive():
                server.shutdown()
                thread.join()
            server.server_close()
            for proc in generators:
                proc.terminate()
            for proc in generators:
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def read_marker(screen):
    image = screen.convert("L")
    width, height = image.size
    for top, bottom in ((0, 0), (0, 24), (0, 48), (24, 0), (24, 24), (48, 0), (48, 48)):
        vh = min(height - top - bottom, width * 9 / 16)
        vw = vh * 16 / 9
        x, y = (width - vw) / 2, top + (height - top - bottom - vh) / 2
        row = [image.getpixel((round(x + vw * (496 + 32*i) / 1920), round(y + vh * 650 / 1080))) for i in range(30)]
        ch, frame = decode(row)
        if ch:
            return ch, frame
    return None, None


def observe(ui, start, duration, target, stop_on_motion=True):
    history, first, moving, prior = [], None, None, None
    while time.monotonic() < start + duration:
        try:
            data = ui.adb("exec-out", "screencap", "-p", binary=True, timeout=6)
            with Image.open(io.BytesIO(data)) as im:
                ch, number = read_marker(im)
        except (OSError, ValueError, subprocess.SubprocessError):
            ch, number = None, None
        elapsed = round(time.monotonic() - start, 3)
        history.append([elapsed, ch, number])
        if ch == target:
            if first is None:
                first = elapsed
            if prior is not None and 0 < (number - prior) % (1 << 20) < (1 << 19):
                if moving is None:
                    moving = elapsed
                if stop_on_motion:
                    break
            prior = number
        else:
            prior = None
    return {"first_visible_upper_s": first, "motion_upper_s": moving, "samples": history}


class PlaybackUI(Scenario):
    """Use Flutter's semantics tree first, bounded OCR only for missing labels."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.stage = "initial"
        self.trial_screen_seen = False
        self.last_labels = []
        size = self.adb("shell", "wm", "size")
        self.width, self.height = map(int, re.findall(r"(\d+)x(\d+)", size)[-1])

    def nodes(self):
        self.editors = []
        self.control_labels = []
        self.safe_errors = []
        path = "/data/local/tmp/nova-playback-hierarchy.xml"
        try:
            self.adb("shell", "rm", "-f", path)
            self.adb("shell", "uiautomator", "dump", path, timeout=6)
            root = ET.fromstring(self.adb("exec-out", "cat", path, timeout=3))
        except (ET.ParseError, OSError, subprocess.SubprocessError):
            return []
        rows = []
        for n in root.iter("node"):
            if n.get("enabled") != "true" or n.get("package") != self.package:
                continue
            bounds = [int(x) for x in re.findall(r"\d+", n.get("bounds", ""))]
            if len(bounds) != 4 or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
                continue
            text_value = n.get("text","")
            desc = n.get("content-desc", "")
            hint = n.get("hint", "") or n.get("hint-text","")
            label = " ".join((text_value,desc,hint)).strip().lower()
            xy = ((bounds[0]+bounds[2])//2, (bounds[1]+bounds[3])//2)
            if n.get("class","").endswith("EditText"):
                self.editors.append({"text": text_value, "description": label, "point": xy,
                                     "bounds": bounds, "focused": n.get("focused")=="true", "index": len(self.editors)})
            if not label or len(list(n.iter("node"))) > 8:
                continue
            self.control_labels.append((label, xy))
            if re.search(r"trial.{0,12}day|essai.{0,12}jour", label, re.S):
                self.trial_screen_seen = True
            for hint_text in APP_ERROR_TEXT:
                if hint_text.lower() in label and hint_text not in self.safe_errors:
                    self.safe_errors.append(hint_text)
            rows.extend((word, *xy) for word in re.findall(r"[\w]+", label))
        self.last_labels = sorted({word for word, _, _ in rows if word in SAFE_UI_WORDS})
        return rows

    def ocr(self):
        try:
            data = self.adb("exec-out", "screencap", "-p", binary=True, timeout=5)
            with Image.open(io.BytesIO(data)) as original:
                image = original.convert("RGB")
                image.thumbnail((832, 468))
                buffer = io.BytesIO()
                image.save(buffer, format="PNG")
            proc = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "11", "tsv"],
                                  input=buffer.getvalue(), capture_output=True, timeout=4,
                                  env={**os.environ, "OMP_THREAD_LIMIT": "1"}, check=True)
            rows = []
            for row in csv.DictReader(io.StringIO(proc.stdout.decode(errors="replace")), delimiter="\t"):
                word = re.sub(r"[^\w]+", "", (row["text"] or "").lower())
                if word:
                    x = (int(row["left"]) + int(row["width"])/2)*self.width/image.width
                    y = (int(row["top"]) + int(row["height"])/2)*self.height/image.height
                    rows.append((word, round(x), round(y)))
            return rows
        except (OSError, ValueError, subprocess.SubprocessError):
            return []

    def words(self, name="current"):
        return self.nodes() or self.ocr()

    def find(self, expression, bounds=(0, 0, 1, 1), timeout=20):
        until = time.monotonic() + timeout
        while True:
            for reader in (self.nodes, self.ocr):
                for label, x, y in reader():
                    if re.fullmatch(expression, label) and bounds[0] <= x/self.width <= bounds[2] and bounds[1] <= y/self.height <= bounds[3]:
                        return x, y
            if time.monotonic() >= until:
                return None

    def manual_form_capture(self, report):
        self.nodes()
        report["app_error_hints"] = list(self.safe_errors)
        report["visible_editors"] = [{"ordinal": e["index"], "bounds": e["bounds"], "focused": e["focused"],
                                     "value_length": len(e["text"])} for e in self.editors]
        # Capture the full form only when the rendered page identity is known.
        # Cover editors whose value isn't part of this test and the status bar.
        labels = " ".join(label for label, _ in self.control_labels)
        if not self.editors or not re.search("source|m3u", labels) or not re.search("xtream|optional|name", labels):
            return
        data = self.adb("exec-out", "screencap","-p",binary=True,timeout=6)
        with Image.open(io.BytesIO(data)) as original:
            image = original.convert("RGB")
            draw = ImageDraw.Draw(image)
            draw.rectangle((0,0,image.width,round(image.height*.05)), fill="black")
            for e in self.editors:
                if e["text"] not in ("", "http://", "https://", "M3U URL", PLAYLIST):
                    draw.rectangle(tuple(e["bounds"]), fill="black")
            image.thumbnail((832,468))
            image.save(self.out/"manual-form-redacted.jpg", quality=82)

    def diagnostics(self, report):
        report["last_stage"] = self.stage
        try:
            self.nodes()
            reverse = self.adb("reverse", "--list", timeout=4)
            report["atlas_local_port_forwarded"] = "tcp:8788 tcp:8788" in reverse
            report["trial_displayed"] = self.trial_screen_seen
            report["last_ui_labels"] = self.last_labels
            image_data = self.adb("exec-out", "screencap", "-p", binary=True, timeout=6)
            with Image.open(io.BytesIO(image_data)) as full:
                # The welcome/home screens can display device identity. Keep
                # only the top branding strip in diagnostics for these stages.
                box = (0, 0, full.width, full.height//4) if self.stage in {"initial","source","form","submit","home"} else (0, 0, full.width, full.height)
                image = full.crop(box).convert("RGB")
                image.thumbnail((560, 315))
                image.save(self.out/"failure-screen.jpg", quality=72)
        except (OSError, ValueError, subprocess.SubprocessError) as err:
            report["diagnostic_error"] = type(err).__name__


APP_ERROR_TEXT = []
for locale in ("en", "fr"):
    catalog = Path(__file__).resolve().parents[2] / "lib" / "l10n" / f"app_{locale}.arb"
    if catalog.is_file():
        translations = json.loads(catalog.read_text())
        for key in ("tvSourceNeedUrl","tvSourceNeedXtream","tvSourceNeedCredentials","tvSourceBadScheme",
                    "tvAddM3uFailed","novaSourceNetwork","novaSourceTimeout","novaSourceDenied","novaSourceWeb",
                    "novaSourceEmpty","novaSourceExpired","tvConnectError"):
            if key in translations:
                APP_ERROR_TEXT.append(translations[key])


SAFE_UI_WORDS = set("trial days left m3u playlist welcome xtream source add url link file movies films tonight favorites playlists settings live direct mire be fr hd fhd search retry responding error unable network stop access code".split())


def manage_local_source(ui, evidence, lock, report, component):
    config_file = os.environ.get("BENCH_ATLAS_CONFIG")
    if not config_file and os.environ.get("RUNNER_TEMP"):
        config_file = str(Path(os.environ["RUNNER_TEMP"]) / "atlas.json")
    if not config_file or not Path(config_file).is_file():
        raise RuntimeError("BENCH_ATLAS_CONFIG for the local QA worker is missing")
    cfg = json.loads(Path(config_file).read_text())
    base = cfg["url"].rstrip("/")
    if base not in {"http://127.0.0.1:8788", "http://localhost:8788"}:
        raise RuntimeError("The benchmark only provisions its own loopback Atlas worker")
    base = "http://127.0.0.1:8788"

    def api(method, route, payload=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        request = Request(base + route, method=method, headers=headers,
                          data=json.dumps(payload).encode() if payload is not None else None)
        with urlopen(request, timeout=9) as reply:
            return json.load(reply)

    ui.stage = "atlas"
    result = report["import_paths"]["managed"] = {"status": "incomplete"}
    token = api("POST", "/api/v1/auth/login", {"email": "admin", "password": cfg["adminSecret"]})["token"]
    deadline = time.monotonic() + 40
    while True:
        devices = api("GET", "/api/v1/devices", token=token)["items"]
        if len(devices) == 1:
            break
        if devices or time.monotonic() >= deadline:
            raise RuntimeError("Expected exactly one registered local QA device")
        time.sleep(1)
    route = "/api/v1/sources/" + quote(devices[0]["mac"], safe="")
    publication = api("PUT", route, {"sources": [{"type":"m3u", "label":"QA marked A and B",
                        "m3u_url": PLAYLIST + "?origin=atlas"}]}, token)
    rev = publication["rev"]
    if type(rev) is not int or rev < 1:
        raise RuntimeError("Local Atlas did not return a valid revision")
    result["revision"] = rev
    # Return to the app through its normal startup route. The persistent
    # worker delivers the published revision and sync state after restart.
    ui.adb("shell", "am", "force-stop", ui.package)
    ui.adb("shell", "am", "start", "-W", "-n", component)
    deadline = time.monotonic() + 110
    while time.monotonic() < deadline:
        status = api("GET", route+"/revisions", token=token)
        result["acknowledged"] = any(row.get("rev") == rev and row.get("state") == "acknowledged" for row in status["revisions"])
        with lock:
            result["playlist_gets"] = evidence["playlist_gets"]["atlas"]
        if result["acknowledged"] and result["playlist_gets"] > 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError(f"Local managed source revision {rev} lacks acknowledgment or app playlist GET")
    if not ui.find("tonight|favorites|favourites|favoris|movies|films", timeout=15):
        ui.adb("shell", "am", "force-stop", ui.package)
        ui.adb("shell", "am", "start", "-W", "-n", component)
        if not ui.find("tonight|favorites|favourites|favoris|movies|films", timeout=25):
            raise RuntimeError("Managed source acknowledged and fetched, but normal home was not confirmed")
    result["home"] = True
    result["status"] = "passed"


def select_url_editor(ui):
    ui.nodes()
    candidates = [e for e in ui.editors if not re.search(r"name|nom|optional|facultatif|epg", e["description"], re.I)]
    explicit = [e for e in candidates if re.search(r"m3u.{0,8}url|url.{0,8}m3u|^https?://$|playlist link|lien m3u", e["description"], re.I)]
    if len(explicit) == 1:
        return explicit[0]
    # The touch form exposes an unlabeled EditText on some Flutter engine
    # versions. Correlate with the URL field's own visible label. Ignore the
    # row of provider shortcuts containing bare http:// and https://.
    anchors = [xy for label, xy in ui.control_labels if re.search(r"\bm3u\s+url\b|\burl\s+m3u\b", label, re.I)]
    for x, y in anchors:
        related = [e for e in candidates if e["bounds"][0] <= x <= e["bounds"][2]
                   and e["bounds"][1]-30 <= y <= e["bounds"][3]]
        if len(related) == 1:
            return related[0]
    # Flutter may expose both fields as empty EditText nodes while drawing their
    # labels itself. The URL label lies inside the URL editor, whereas the
    # http:// shortcut row is outside both editors.
    words = ui.ocr() if candidates else []
    rendered = []
    for editor in candidates:
        left, top, right, bottom = editor["bounds"]
        inside = [(word, x, y) for word, x, y in words if left <= x <= right and top <= y <= bottom]
        has_url_label = any(
            abs(y - other_y) <= .15 * (bottom - top) and abs(x - other_x) <= .2 * (right - left)
            for word, x, y in inside if word == "m3u"
            for other_word, other_x, other_y in inside if other_word == "url"
        )
        if has_url_label:
            rendered.append(editor)
    if len(rendered) == 1:
        return rendered[0]
    # On a touch layout the optional name follows the URL. Only select a
    # blank unlabeled editor if the other editable node explicitly says Name.
    if len(candidates) == 1 and len(ui.editors) >= 2:
        return candidates[0]
    return None


def focused_url_editor(ui, prior):
    ui.nodes()
    focused = [e for e in ui.editors if e["focused"] and not re.search(r"name|nom|optional|epg", e["description"], re.I)]
    if len(focused) != 1:
        return None
    target = focused[0]
    # When IME appears the field bounds may move vertically. Require same
    # horizontal range, and explicit URL identity or same editable ordinal.
    if target["index"] != prior["index"] and not re.search(r"m3u\s+url|url\s+m3u", target["description"], re.I):
        return None
    if abs(target["point"][0]-prior["point"][0]) > ui.width * .15:
        return None
    return target


def verified_text(ui, result):
    field = None
    end = time.monotonic() + 22
    while time.monotonic() < end and not field:
        field = select_url_editor(ui)
        if not field:
            time.sleep(.25)
    if not field:
        raise RuntimeError("No editable M3U URL field could be identified; shortcut buttons are excluded")
    ui.adb("shell","input","tap", *map(str,field["point"]))
    focused = None
    for _ in range(3):
        focused = focused_url_editor(ui, field)
        if focused:
            break
        time.sleep(.25)
    if not focused:
        raise RuntimeError("The correct URL editor did not have Android input focus")
    before = focused["text"]
    result["editor"] = {"x": focused["point"][0], "y": focused["point"][1],
                        "ordinal": focused["index"], "focused": True, "before_length": len(before),
                        "before": before if before in ("","http://","https://","M3U URL",PLAYLIST) else "redacted"}
    if len(before) > 160:
        raise RuntimeError("Unexpected content length in synthetic source field")
    ui.adb("shell","input","keyevent","KEYCODE_MOVE_END",*(["KEYCODE_DEL"] * max(16, len(before) + 2)))
    ui.adb("shell","input","text",PLAYLIST)
    for _ in range(3):
        entered = focused_url_editor(ui, field)
        if entered:
            value = entered["text"]
            result["entered_length"] = len(value)
            # Never log a private source. Record only our known test value or
            # one of the known duplicate-scheme errors, otherwise redact.
            result["entered_value"] = value if value in ("",PLAYLIST,"http://"+PLAYLIST,"https://"+PLAYLIST) else "redacted"
            if value == PLAYLIST:
                result["url_verified"] = True
                return
        time.sleep(.25)
    raise RuntimeError("The raw text of the focused URL editor was not the exact synthetic URL")


def add_url_manually(ui, evidence, lock, report):
    result = report["import_paths"]["manual"] = {"status": "incomplete", "url_verified": False}
    ui.stage = "source"
    source_btn = ui.find("m3u", timeout=22)
    if source_btn is None:
        raise RuntimeError("Normal welcome screen did not expose its M3U button")
    ui.adb("shell", "input", "tap", *map(str, source_btn))
    ui.stage = "form"
    verified_text(ui, result)
    result["url_confirmed_at_s"] = round(time.monotonic()-ui.started,3)
    ui.stage = "submit"
    ime = ui.adb("shell", "dumpsys", "input_method", timeout=6)
    if re.search(r'mInputShown=true|mIsInputViewShown=true|mImeWindowVis=0x3', ime):
        ui.key("KEYCODE_BACK", .5)
    button = None
    for _ in range(4):
        button = ui.find("connect|connection|connexion|load|charger|connecter", timeout=4)
        if button:
            break
        ui.adb("shell","input","swipe", str(round(ui.width*.73)), str(round(ui.height*.85)),
               str(round(ui.width*.73)), str(round(ui.height*.32)), "350")
        time.sleep(.4)
    if not button:
        raise RuntimeError("Verified URL but enabled Connect button could not be reached")
    result["button"] = {"x":button[0], "y":button[1]}
    ui.adb("shell","input","tap",*map(str,button))
    result["submitted_at_s"] = round(time.monotonic()-ui.started,3)
    if not ui.find("tonight|favorites|favourites|favoris|movies|films", timeout=26):
        raise RuntimeError("Confirmed URL and tapped Connect, but home did not appear")
    with lock:
        result["playlist_gets"] = evidence["playlist_gets"]["manual"]
    if not result["playlist_gets"]:
        raise RuntimeError("No GET of the manually entered synthetic playlist")
    result["home"] = True
    result["home_at_s"] = round(time.monotonic()-ui.started,3)
    result["status"] = "passed"


def launch(ui, setup_wait, evidence, lock, report, manual_only=False):
    package = ui.package
    component = ui.adb("shell", "cmd", "package", "resolve-activity", "--brief", "-a",
                       "android.intent.action.MAIN", "-c", "android.intent.category.LEANBACK_LAUNCHER", package).strip().splitlines()[-1]
    if not component.startswith(package + "/"):
        raise RuntimeError(f"No TV launcher for {package}: {component}")
    ui.adb("shell", "am", "force-stop", package)
    ui.adb("shell", "am", "start", "-W", "-n", component)
    if setup_wait:
        print(f"Load {PLAYLIST} and open {TITLES['A']} on {ui.serial}", flush=True)
        return observe(ui, time.monotonic(), setup_wait, "A") | {"opening_metric": "manual setup, excluded"}
    report["import_paths"] = {}
    try:
        add_url_manually(ui, evidence, lock, report)
        report["active_import_mode"] = "manual"
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as err:
        report["import_paths"]["manual"].update(status="failed", reason=str(err))
        manual = report["import_paths"]["manual"]
        with lock:
            manual["playlist_gets"] = evidence["playlist_gets"]["manual"]
        ui.diagnostics(manual)
        try:
            ui.manual_form_capture(manual)
        except (ValueError,OSError,subprocess.SubprocessError) as capture_error:
            manual["snapshot_error"] = type(capture_error).__name__
        if manual_only:
            report["active_import_mode"] = "manual"
            raise
        report["active_import_mode"] = "managed local Atlas"
        manage_local_source(ui, evidence, lock, report, component)
    if manual_only:
        return
    ui.stage = "home"
    live_button = ui.find("live|direct", timeout=18)
    if live_button is not None:
        ui.adb("shell", "input", "tap", *map(str, live_button))
    else:
        ui.key("KEYCODE_DPAD_CENTER", 2)
    if not ui.find("mire", (.15, 0, .66, 1), timeout=8) and live_button is not None:
        ui.adb("shell", "input", "tap", *map(str, live_button))
    ui.stage = "grid"
    # Select BE by its regional label. If OCR drops the two-letter prefix,
    # use the upper Mire row (BE precedes FR in both playlist and sort order).
    point = ui.find("be", (.20, 0, .60, 1), timeout=4)
    if point is None:
        deadline = time.monotonic() + 26
        while time.monotonic() < deadline:
            rows = sorted((y, x) for word, x, y in ui.words()
                          if word == "mire" and .20 < x / ui.width < .60)
            if len(rows) >= 2:
                point = (rows[0][1], rows[0][0])
                break
            time.sleep(.5)
    if point is None:
        raise RuntimeError("Could not identify BE: Mire HD in the two-row catalog")
    ui.stage = "open_A"
    start = time.monotonic()
    ui.adb("shell", "input", "tap", *map(str, point))
    # A row tap can open the player directly or select the preview. Only a
    # full-screen marker can pass the probe; never include this probe in TTID.
    opened = observe(ui, start, 5, "A")
    if opened["motion_upper_s"] is not None:
        return opened | {"opening_metric": "row-tap-to-fullscreen"}
    start = time.monotonic()
    ui.adb("shell", "input", "keyevent", "KEYCODE_DPAD_CENTER")
    return observe(ui, start, 25, "A") | {"opening_metric": "select-to-fullscreen"}


def summarize(trials):
    values = sorted(t["motion_upper_s"] for t in trials if t["motion_upper_s"] is not None)
    return {"attempted": len(trials), "confirmed": len(values),
            "median_success_s": statistics.median(values) if values else None,
            "p95_s": values[math.ceil(.95 * len(values)) - 1] if values and len(values) == len(trials) else None}


def exercise(args, ui, report, evidence, lock, opening=None):
    report["opening"] = launch(ui, args.setup_wait, evidence, lock, report) if opening is None else opening
    if report["opening"]["motion_upper_s"] is None:
        raise RuntimeError("No independently verified full-screen movement on channel A")
    # Keep B available during A's outage. The independent probe reads only
    # the manifest, not a segment, so it cannot mimic an on-device player.
    with lock:
        evidence["blocked"] = "A"
        previous_B_requests = evidence["B_request_count"]
    try:
        witness_request = Request(f"http://127.0.0.1:{PORT}/B/index.m3u8", headers={"X-QA-Origin-Witness": "1"})
        with urlopen(witness_request, timeout=4) as witness:
            report["witness_B_online"] = witness.status == 200 and b"#EXTINF" in witness.read()
        cut = observe(ui, time.monotonic(), args.cut, "A", False)
        report["cut"] = cut
    finally:
        with lock:
            evidence["blocked"] = None
            refused = evidence["refused"]
            initial_segments = evidence["delivered"]["A"]
            stamp = evidence["restored_at"] = time.monotonic()
    restored = observe(ui, stamp, 32, "A", False)
    report["restored"] = restored
    unexpected = [sample for sample in cut["samples"] + restored["samples"] if sample[1] == "B"]
    with lock:
        report["fault"] = {"refused_player_requests": refused, "new_A_segments_after_restore": evidence["delivered"]["A"] - initial_segments,
                           "wrong_channel_frames": len(unexpected), "identified_while_cut": sum(bool(r[1]) for r in cut["samples"])}
        B_requests = evidence["B_request_count"] - previous_B_requests
        report["fault"]["device_B_requests_without_navigation"] = B_requests
        fresh = evidence["first_A_after_restore"]
    after_fresh = [row for row in restored["samples"] if fresh is not None and row[0] >= fresh]
    resumed = next((b[0] for a, b in zip(after_fresh, after_fresh[1:])
                    if a[1] == b[1] == "A" and 0 < (b[2] - a[2]) % (1 << 20) < (1 << 19)), None)
    report["fault"]["automatic_same_channel_motion_upper_s"] = resumed
    issues = []
    if not refused or unexpected or B_requests or not report["witness_B_online"]:
        issues.append("Fault unverified or another channel was requested/displayed")
    if resumed is None:
        issues.append("Automatic same-channel recovery not demonstrated")
        # A retry is a separate, user-initiated observation; it cannot pass
        # the automatic recovery test. It can restore a baseline for zapping.
        retry_start = time.monotonic()
        ui.adb("shell", "input", "keyevent", "KEYCODE_DPAD_CENTER")
        report["manual_retry"] = observe(ui, retry_start, 20, "A")
    baseline = observe(ui, time.monotonic(), 6, "A")
    if baseline["motion_upper_s"] is None:
        raise RuntimeError("; ".join(issues + ["No A motion as a baseline for zaps"]))
    # Stay on this exact device and playlist. Alternate both directions. A
    # missing sample is a failed attempt and stops the sequence to avoid
    # sending an ambiguous navigation action to an unknown screen.
    current, trials = "A", []
    report["zaps"] = trials
    for i in range(args.zaps):
        target = "B" if current == "A" else "A"
        key = args.next_key if current == "A" else args.prev_key
        start = time.monotonic()
        ui.adb("shell", "input", "keyevent", key)
        observed = observe(ui, start, 15, target)
        trials.append({"n": i + 1, "target": target, "key": key, **observed})
        report["zap_summary"] = summarize(trials)
        if observed["motion_upper_s"] is None:
            raise RuntimeError(f"Zap {i+1} to {target} was not confirmed")
        current = target
    if issues:
        raise RuntimeError("; ".join(issues))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--serial", default=os.environ.get("ANDROID_SERIAL", "emulator-5554"))
    parser.add_argument("--package", default="com.sevenmotion.novatube.tv.qa")
    parser.add_argument("--manual-only", action="store_true", default=os.environ.get("BENCH_MANUAL_ONLY")=="1")
    parser.add_argument("--setup-wait", type=int, default=0, help="Seconds allowed for manual playlist setup in another player")
    parser.add_argument("--cut", type=int, default=45)
    parser.add_argument("--zaps", type=int, default=20)
    parser.add_argument("--next-key", default="KEYCODE_CHANNEL_DOWN")
    parser.add_argument("--prev-key", default="KEYCODE_CHANNEL_UP")
    args = parser.parse_args()
    if args.manual_only and args.setup_wait:
        parser.error("--manual-only requires the normal NovaTube manual import")
    if args.cut < 1 or args.zaps < 1 or args.setup_wait < 0:
        parser.error("Supply positive cut/zap counts and a nonnegative setup wait")
    args.output = args.output / ("channel-failure-" + args.package)
    args.output.mkdir(parents=True, exist_ok=True)
    ui = PlaybackUI(args.output, args.serial, package=args.package)
    report = {"package": args.package, "status": "incomplete", "requested_zaps": args.zaps,
              "requested_outage_s": args.cut, "fixture_channels": TITLES, "timing": "Host dispatch to sampled composited frame, upper bound"}
    try:
        report["api"] = ui.adb("shell", "getprop", "ro.build.version.sdk").strip()
        report["ram_kib"] = int(ui.adb("shell", "cat", "/proc/meminfo").splitlines()[0].split()[1])
        report["model"] = ui.adb("shell", "getprop", "ro.product.model").strip()
        pkg = ui.adb("shell", "pm", "path", args.package).strip().splitlines()
        if len(pkg) == 1 and pkg[0].startswith("package:"):
            report["apk_sha256"] = ui.adb("shell", "sha256sum", pkg[0][len("package:"):]).split()[0]
        ui.adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        with fixture() as (evidence, lock):
            if args.manual_only:
                report.update(case="manual source import only", requested_zaps=0, requested_outage_s=0)
                launch(ui, 0, evidence, lock, report, manual_only=True)
            else:
                exercise(args, ui, report, evidence, lock)
        report["status"] = "passed"
    except Exception as exc:
        report["error"] = str(exc)
        ui.diagnostics(report)
        raise
    finally:
        (args.output / "observations.json").write_text(json.dumps(report, indent=2) + "\n")
        subprocess.run(["adb", "-s", args.serial, "reverse", "--remove", f"tcp:{PORT}"], check=False)
    print(json.dumps(report["import_paths"] if args.manual_only else report["zap_summary"]))


if __name__ == "__main__":
    main()
