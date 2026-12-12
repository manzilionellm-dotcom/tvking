#!/usr/bin/env python3
"""Observation externe identique des APK Emotion, uniquement sur mires locales.

L'appareil doit être un émulateur jetable. Aucun APK n'est instrumenté. Le
chronomètre part juste avant une sélection tactile/D-pad et s'arrête sur la
première capture qui montre la mire attendue, ensuite confirmée en mouvement.
Le résultat est une BORNE OBSERVÉE, incluant la commande ADB et screencap ;
ce n'est ni un événement natif précis ni une mesure de fluidité sur TV réelle.

Ce programme n'accepte pas de source fournisseur. Il ne collecte ni logcat,
ni XML, ni URL dans ses résultats. La source locale arrive par fichier privé.
"""

import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import shlex
import statistics
import subprocess
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
from PIL import Image

from witness_server import PALETTES, write_json

PACKAGE = "com.manzilionellm.tvking.emotionreview3"
ADD = ("Ajouter une liste", "Add an M3U list", "Ajouter une liste M3U", "Add a playlist")
LOAD = ("Charger mes chaînes", "Load my channels")
FULL = ("Plein écran", "Full screen", "Fullscreen")
MIN_MOTION = .02


class QAError(RuntimeError):
    """Code fixe exportable ; jamais une sortie d'outil ou une URL."""


def norm(value):
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(c))


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def script_hashes():
    root = Path(__file__).resolve().parent
    scripts = sorted(root.glob("*.py"))
    launcher = root.parent / "toolchains/launch_avd.py"
    if launcher.is_file():
        scripts.append(launcher)
    return {path.name: sha256(path) for path in scripts}


def host_resource_snapshot():
    # Read-only context for the observed host-memory failures. These are
    # host/cgroup values, not Android device speed or per-app counters.
    result = {"monotonic_ns": time.monotonic_ns(), "wall_ns": time.time_ns()}
    for label, path in {"loadavg": "/proc/loadavg", "memory_current": "/sys/fs/cgroup/memory.current",
                        "memory_max": "/sys/fs/cgroup/memory.max", "memory_events": "/sys/fs/cgroup/memory.events",
                        "cpu_max": "/sys/fs/cgroup/cpu.max"}.items():
        try:
            result[label] = Path(path).read_text().strip()[:1000]
        except OSError:
            result[label] = None
    return result


def nearest_rank(values, percentile):
    return sorted(values)[math.ceil(len(values) * percentile) - 1] if values else None


def decode_png(raw, roi):
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    x0, y0, x1, y1 = map(int, roi)
    if not (0 <= x0 < x1 <= im.width and 0 <= y0 < y1 <= im.height):
        raise QAError("video_region_outside_screen")
    # Les mires font 16:9 : garder les bandes éventuelles hors comparaison.
    width, height = x1-x0, y1-y0
    target_width = min(width, height * 16/9)
    target_height = target_width * 9/16
    cx, cy = (x0+x1)/2, (y0+y1)/2
    crop = im.crop((round(cx-target_width/2), round(cy-target_height/2),
                    round(cx+target_width/2), round(cy+target_height/2)))
    return np.asarray(crop.resize((320, 180)), dtype=np.int16)


def witness_present(frame, channel):
    # Échantillons au cœur des quatre rectangles ; tolérance codec limitée.
    locations = [(32, 18), (272, 18), (32, 157), (272, 157)]
    colors = []
    for (x, y), expected in zip(locations, PALETTES[channel]):
        rgb = np.median(frame[y-5:y+6, x-6:x+7], axis=(0, 1))
        colors.append(float(np.max(np.abs(rgb-np.asarray(expected)))))
    return max(colors) < 70, round(max(colors), 2)


def motion_fraction(left, right):
    # Deux zones indépendantes de la mire, hors centre/spinner, titres,
    # marqueurs et commandes de bas d'écran. Le mouvement doit exister
    # dans LES DEUX : un overlay localisé ne suffit pas. Normaliser une
    # transformation uniforme de luminosité/contraste exclut les fondus.
    fractions = []
    for x0, x1 in ((32, 112), (208, 288)):
        a = left[45:135, x0:x1].astype(np.float64)
        b = right[45:135, x0:x1].astype(np.float64)
        qa, qb = np.percentile(a, [10, 90], axis=(0, 1)), np.percentile(b, [10, 90], axis=(0, 1))
        gain = (qb[1]-qb[0])/np.maximum(qa[1]-qa[0], 1)
        offset = np.median(b-a*gain, axis=(0, 1))
        fractions.append(float(np.mean(np.max(np.abs(b-a*gain-offset), axis=2) > 16)))
    return min(fractions)


def during_controlled_outage(observed_at, started, restored):
    return started is not None and observed_at >= started and (restored is None or observed_at < restored)


def journey_verdict(preview, fullscreen, returned, selected, focused=None):
    checks = [preview == "success", fullscreen == "success", returned == "success", selected is True]
    if focused is not None:
        checks.append(focused is True)
    return "pass" if all(checks) else "partial" if any(checks) else "fail"


class Device:
    def __init__(self, serial, profile):
        self.serial, self.profile = serial, profile
        if not serial.startswith("emulator-") or self.shell("getprop", "ro.kernel.qemu").strip() != "1":
            raise QAError("ephemeral_emulator_required")
        if profile == "tv" and "android.software.leanback" not in self.shell("pm", "list", "features"):
            raise QAError("android_tv_image_required")
        self.activity = None
        self.evidence_dir = None
        self.import_preparation = []
        self.preparation_history = []
        self._dismiss_fallback_apks = set()
        self._installed_apk_key = None
        self.last_navigation = None

    def adb(self, *args, timeout=30, check=True, input_bytes=None):
        try:
            completed = subprocess.run(["adb", "-s", self.serial, *args], input=input_bytes,
                                       capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise QAError("adb_operation_timeout") from None
        if check and completed.returncode:
            raise QAError("adb_operation_failed")
        return completed.stdout

    def shell(self, *args, **kwargs):
        # ADB shell joint ses arguments : la citation est faite ici, sans
        # remettre la sortie dans une exception. Ce harness refuse toutes
        # les sources externes ; seuls les paramètres de la mire sont saisis.
        # -T évite le pseudo-terminal ; une commande explicite ne dépend
        # pas de la durée de vie d'un shell interactif alimenté par stdin.
        script = " ".join(shlex.quote(str(x)) for x in args) + "\n"
        return self.adb("shell", "-T", script, **kwargs).decode(errors="replace")

    def key(self, key):
        self.shell("input", "keyevent", key)

    def tap(self, x, y):
        self.shell("input", "tap", str(x), str(y))

    def tree(self):
        remote = "/sdcard/emotion-private-qa-ui.xml"
        self.shell("rm", "-f", remote)
        result = self.shell("uiautomator", "dump", remote, timeout=25)
        if "dumped to:" not in result:
            raise QAError("fresh_ui_tree_unavailable")
        raw = self.shell("cat", remote)
        self.shell("rm", "-f", remote)
        try:
            return ET.fromstring(raw)
        except ET.ParseError:
            raise QAError("invalid_ui_tree") from None

    @staticmethod
    def bounds(node):
        values = list(map(int, re.findall(r"-?\d+", node.get("bounds", ""))))
        return values if len(values) == 4 and values[2] > values[0] and values[3] > values[1] else None

    @staticmethod
    def text(node):
        return "\n".join(filter(None, [node.get("text"), node.get("content-desc")]))

    def matches(self, tree, labels):
        wanted = set(map(norm, labels))
        nodes = [n for n in tree.iter("node") if self.bounds(n) and
                 wanted.intersection(norm(v.strip()) for v in self.text(n).splitlines())]
        return sorted(nodes, key=lambda n: (n.get("clickable") != "true", len(self.text(n))))

    def wait(self, labels, timeout=45):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                tree = self.tree()
                if self.matches(tree, labels):
                    return tree
            except QAError:
                pass
            time.sleep(.25)
        raise QAError("expected_ui_not_found")

    @staticmethod
    def center(box):
        return ((box[0]+box[2])//2, (box[1]+box[3])//2)

    def direction(self, current, target):
        cx, cy = self.center(current)
        tx, ty = self.center(target)
        overlap_x = max(current[0], target[0]) < min(current[2], target[2])
        overlap_y = max(current[1], target[1]) < min(current[3], target[3])
        if overlap_x and current[3] <= target[1]:
            return "DOWN"
        if overlap_x and target[3] <= current[1]:
            return "UP"
        if overlap_y and current[2] <= target[0]:
            return "RIGHT"
        if overlap_y and target[2] <= current[0]:
            return "LEFT"
        return ("RIGHT" if tx > cx else "LEFT") if abs(tx-cx) > abs(ty-cy) else ("DOWN" if ty > cy else "UP")

    def semantic_signature(self, tree):
        # In-memory comparison only, never export the UI tree or field text.
        return tuple((self.text(n), n.get("bounds"), n.get("focused"), n.get("selected"))
                     for n in tree.iter("node") if self.bounds(n))

    def choose(self, labels, activate=True):
        wanted = set(map(norm, labels))
        history = set()
        trace = []
        self.last_navigation = {"method": "touch" if self.profile == "phone" else "dpad",
                                "status": "in_progress", "directions": trace}
        for attempt in range(32):
            tree = self.wait(labels, timeout=12)
            target = self.matches(tree, labels)[0]
            if self.profile == "phone":
                if not activate and target.get("selected") == "true":
                    return tree
                self.tap(*self.center(self.bounds(target)))
                time.sleep(.4)
                return tree
            focused = [n for n in tree.iter("node") if n.get("focused") == "true" and self.bounds(n)]
            current = focused[-1] if focused else None
            same_label = current is not None and bool(wanted.intersection(norm(v.strip()) for v in self.text(current).splitlines()))
            if current is not None and (self.bounds(current) == self.bounds(target) or same_label):
                self.last_navigation.update(status="focused", semantic_focus_match=same_label)
                if activate:
                    self.key("KEYCODE_DPAD_CENTER")
                    time.sleep(1.2 if attempt == 0 else .4)
                    if attempt == 0:
                        again = self.tree()
                        still = [n for n in again.iter("node") if n.get("focused") == "true" and self.bounds(n)]
                        if (still and self.bounds(still[-1]) == self.bounds(current)
                                and self.semantic_signature(again) == self.semantic_signature(tree)):
                            # Same safeguard as the immutable Test7 smoke:
                            # Android can consume the first OK to leave touch mode.
                            self.key("KEYCODE_DPAD_CENTER")
                            self.last_navigation["unchanged_ui_ok_repeated"] = True
                return tree
            direction = self.direction(self.bounds(current), self.bounds(target)) if current is not None else ("DOWN" if attempt % 2 == 0 else "RIGHT")
            state = (tuple(self.bounds(current)) if current is not None else None, direction)
            cycle = state in history
            if cycle:
                direction = ("DOWN", "RIGHT", "UP", "LEFT")[attempt % 4]
            history.add(state)
            trace.append({"key": direction, "cycle_escape": cycle,
                          "focus_bounds": self.bounds(current) if current is not None else None,
                          "target_bounds": self.bounds(target)})
            self.key("KEYCODE_DPAD_" + direction)
        self.last_navigation["status"] = "bounded_path_exhausted"
        raise QAError("dpad_target_unreachable")

    def dismiss_import_banner(self, labels):
        """Setup only: preserve the old TV D-pad limitation, then close it.

        Channel selection, fullscreen and Back never use this fallback.
        A repeated import of the exact same APK reuses the already observed
        setup limitation instead of repeating 32 trapped directions.
        """
        cached = self._installed_apk_key in self._dismiss_fallback_apks
        preparation_start = time.monotonic()
        event = {"operation": "dismiss_import_banner", "profile": self.profile,
                 "outside_playback_timing": True, "cached_same_apk_limitation": cached}
        try:
            if not cached:
                try:
                    self.choose(labels)
                    event.update(method="touch" if self.profile == "phone" else "dpad",
                                 dpad_path_status="passed" if self.profile == "tv" else "not_applicable")
                    deadline = time.monotonic()+8
                    while time.monotonic() < deadline:
                        if not self.matches(self.tree(), labels):
                            break
                    else:
                        raise QAError("import_close_action_did_not_dismiss")
                    event["banner_dismissed"] = True
                    return
                except QAError as error:
                    if self.profile != "tv" or str(error) != "dpad_target_unreachable":
                        raise
                    event["failed_dpad_navigation"] = self.last_navigation
            tree = self.tree()
            matches = self.matches(tree, labels)
            if not matches:
                raise QAError("import_close_disappeared_before_setup_fallback")
            event.update(method="setup_touch_fallback", dpad_path_status="failed_bounded_path",
                         interpretation="TV import-banner D-pad path failed; touch closes preparation banner only. D-pad-only import is not validated.")
            if self.evidence_dir is not None:
                filename = f"import-close-dpad-blocked-{len(self.preparation_history)+1:03d}.png"
                raw, _, _ = self.screenshot()
                (self.evidence_dir / filename).write_bytes(raw)
                event["blocked_screenshot"] = filename
            self.tap(*self.center(self.bounds(matches[0])))
            deadline = time.monotonic()+8
            while time.monotonic() < deadline:
                if not self.matches(self.tree(), labels):
                    break
            else:
                raise QAError("import_close_setup_touch_did_not_dismiss")
            event["banner_dismissed"] = True
            self._dismiss_fallback_apks.add(self._installed_apk_key)
            # The failed path may have scrolled the group column. Move to
            # its top through actual keys before searching the witness group;
            # otherwise RIGHT on the last group can select the wrong source.
            self.choose(("Chaînes", "Channels"), activate=False)
            tree = self.tree()
            total_label = r"(?:toutes les chaines|all channels)\s*·\s*\d+"
            if not any(re.fullmatch(total_label, norm(line)) for node in tree.iter("node")
                       if self.bounds(node) for line in self.text(node).splitlines()):
                # The menu keeps its own focus while the virtual group list
                # can remain scrolled. Enter a visible group with keys, then
                # walk UP until the total is actually exposed again.
                groups = [(self.bounds(node)[1], line) for node in tree.iter("node")
                          if self.bounds(node) for line in self.text(node).splitlines()
                          if re.fullmatch(r"(?:emotion witness|qa variants|qa group \d+)\s*·\s*\d+", norm(line))]
                if not groups:
                    raise QAError("import_group_focus_anchor_unavailable")
                self.choose((min(groups)[1],), activate=False)
                for _ in range(20):
                    tree = self.tree()
                    if any(re.fullmatch(total_label, norm(line)) for node in tree.iter("node")
                           if self.bounds(node) for line in self.text(node).splitlines()):
                        break
                    self.key("KEYCODE_DPAD_UP")
                else:
                    raise QAError("import_group_total_not_revealed_with_dpad")
            event["focus_restored_with_dpad"] = True
        except QAError as error:
            event["failure"] = str(error)
            raise
        finally:
            event["preparation_observed_ms"] = round((time.monotonic()-preparation_start)*1000, 3)
            self.import_preparation.append(event)
            self.preparation_history.append(event)
            if self.evidence_dir is not None:
                write_json(self.evidence_dir / "import-preparation-events.json", self.preparation_history)

    def channel(self, name):
        tree = self.tree()
        for n in tree.iter("node"):
            for label in self.text(n).splitlines():
                if re.fullmatch(r"(?:chaine|channel)\s+\d+\s*·\s*" + re.escape(norm(name)), norm(label)):
                    if self.bounds(n):
                        return label
        raise QAError("witness_channel_not_visible")

    def group(self, group_name="Emotion Witness", expected_count=3, ready_channel="QA Witness B"):
        tree = self.tree()
        for n in tree.iter("node"):
            for label in self.text(n).splitlines():
                expression = re.escape(norm(group_name))+r"\s*·\s*"+str(expected_count)
                if re.fullmatch(expression, norm(label)) and self.bounds(n):
                    self.choose((label,))
                    return
        # L'import complet peut déjà avoir ouvert le groupe Toutes les chaînes.
        self.channel(ready_channel)

    def catalogue_summary(self, expected_total=None):
        tree = self.tree()
        groups, totals = [], []
        for node in tree.iter("node"):
            if not self.bounds(node):
                continue
            for label in self.text(node).splitlines():
                matched = re.fullmatch(r"(?:toutes les chaines|all channels)\s*·\s*(\d+)", norm(label))
                if matched:
                    totals.append(int(matched.group(1)))
                # This harness accepts only its own synthetic source; these
                # group labels are safe to retain and are observed UI text.
                if re.fullmatch(r"(?:emotion witness|qa group \d+)\s*·\s*\d+", norm(label)):
                    groups.append(label)
        unique = sorted(set(totals))
        return {"displayed_catalogue_count": unique[0] if len(unique) == 1 else None,
                "expected_catalogue_count": expected_total,
                "entire_catalogue_count_verified": len(unique) == 1 and unique[0] == expected_total,
                "visible_synthetic_group_labels": sorted(set(groups))}

    def wait_catalogue_count(self, expected_total, timeout=60):
        if type(expected_total) is not int or expected_total < 1:
            raise QAError("expected_catalogue_size_unavailable")
        deadline = time.monotonic()+timeout
        last = None
        while time.monotonic() < deadline:
            last = self.catalogue_summary(expected_total)
            if last["entire_catalogue_count_verified"]:
                return last
            time.sleep(.3)
        return last

    def selection_state(self, name):
        # Called after a timed observation, never during its sampling loop.
        # A delivered input command is not proof that the app selected B.
        label = self.channel(name)
        tree = self.wait((label,), timeout=12)
        node = self.matches(tree, (label,))[0]
        selected = node.get("selected") == "true"
        focused = node.get("focused") == "true" if self.profile == "tv" else None
        return {"selected": selected, "focused": focused,
                "verified": selected and (self.profile != "tv" or focused is True)}

    def preview_box(self, name):
        labels = ("Aperçu vidéo de " + name, "Video preview of " + name)
        tree = self.wait(labels)
        return self.bounds(self.matches(tree, labels)[0])

    def launch(self):
        if self.activity is None:
            category = "android.intent.category.LEANBACK_LAUNCHER" if self.profile == "tv" else "android.intent.category.LAUNCHER"
            output = self.shell("cmd", "package", "resolve-activity", "--brief", "-a",
                                "android.intent.action.MAIN", "-c", category, PACKAGE)
            candidates = [s for s in output.splitlines() if s.startswith(PACKAGE + "/")]
            if len(candidates) != 1:
                raise QAError("review_activity_unavailable")
            self.activity = candidates[0]
        self.shell("am", "start", "-W", "-n", self.activity)

    def stop(self):
        self.shell("am", "force-stop", PACKAGE, check=False)

    def screenshot(self):
        start = time.monotonic_ns()
        raw = self.adb("exec-out", "screencap", "-p", timeout=15)
        return raw, start, time.monotonic_ns()

    def install(self, apk):
        self.stop()
        self.adb("uninstall", PACKAGE, timeout=60, check=False)
        data = self.adb("install", "--no-streaming", str(apk), timeout=180)
        if b"Success" not in data:
            raise QAError("apk_install_failed")
        self.activity = None
        self._installed_apk_key = str(apk.resolve())

    def import_source(self, source_file, group_name="Emotion Witness", expected_count=3, ready_channel="QA Witness B"):
        self.import_preparation = []
        source = source_file.read_text().strip()
        address = urlsplit(source)
        if address.hostname not in ("127.0.0.1", "localhost"):
            raise QAError("only_local_synthetic_source_permitted")
        self.adb("reverse", f"tcp:{address.port}", f"tcp:{address.port}")
        self.launch()
        self.choose(ADD)
        tree = self.wait(("M3U URL", "URL M3U"))
        fields = [n for n in tree.iter("node") if n.get("class") == "android.widget.EditText" and self.bounds(n)]
        if fields:
            field = sorted(fields, key=lambda n: self.bounds(n)[1])[0]
        else:
            # Android TV expose d'abord une View readonly sous le libellé URL.
            anchor = self.matches(tree, ("M3U URL", "URL M3U"))[0]
            ab = self.bounds(anchor)
            candidates = [n for n in tree.iter("node") if self.bounds(n) and
                          n.get("focusable") == "true" and not self.text(n).strip() and
                          self.bounds(n)[1] >= ab[3] and self.bounds(n)[0] >= ab[0]]
            if not candidates:
                raise QAError("source_input_unavailable")
            field = min(candidates, key=lambda n: self.bounds(n)[1])
        self.tap(*self.center(self.bounds(field)))
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            tree = self.tree()
            if any(n.get("class") == "android.widget.EditText" and n.get("focused") == "true" for n in tree.iter("node")):
                break
        else:
            raise QAError("source_input_not_editable")
        self.shell("input", "text", source)
        self.key("KEYCODE_BACK")
        self.choose(LOAD)
        end = time.monotonic() + 120
        while time.monotonic() < end:
            tree = self.tree()
            later = self.matches(tree, ("Later", "Plus tard", "Not now", "Pas maintenant"))
            close = self.matches(tree, ("Close", "Fermer"))
            if later:
                self.choose((self.text(later[0]).splitlines()[0],))
                continue
            if close:
                self.dismiss_import_banner((self.text(close[0]).splitlines()[0],))
                # Import finished before its Close banner. UIAutomator and
                # a bounded D-pad recovery can consume the original import
                # deadline; witness-group navigation receives its own budget.
                end = time.monotonic()+60
                continue
            try:
                self.group(group_name, expected_count, ready_channel)
                return
            except QAError:
                time.sleep(.5)
        raise QAError("import_timeout")

    def selection(self, target_name):
        label = self.channel(target_name)
        tree = self.wait((label,))
        target = self.matches(tree, (label,))[0]
        if target.get("selected") == "true":
            raise QAError("target_already_selected")
        if self.profile == "phone":
            coordinates = self.center(self.bounds(target))
            return lambda: self.tap(*coordinates)
        focused = [n for n in tree.iter("node") if n.get("focused") == "true" and self.bounds(n)]
        if not focused:
            raise QAError("dpad_focus_unavailable")
        current_box, target_box = self.bounds(focused[-1]), self.bounds(target)
        distance = abs(self.center(current_box)[1]-self.center(target_box)[1])
        if distance > 1.5 * max(current_box[3]-current_box[1], target_box[3]-target_box[1]):
            raise QAError("timed_dpad_target_not_adjacent")
        direction = self.direction(current_box, target_box)
        return lambda: self.key("KEYCODE_DPAD_" + direction)


class Benchmark:
    def __init__(self, plan, out):
        self.plan, self.out = plan, out
        out.mkdir(parents=True, exist_ok=True)
        self.device = Device(plan["serial"], plan["profile"])
        self.device.evidence_dir = out
        self.source = Path(plan["playlist_url_file"])
        self.stats = Path(plan["server_stats_file"])
        self.control = Path(plan["server_control_file"])
        self.rows = []
        self.skipped = []
        self.timeout = float(plan.get("timeout_seconds", 20))
        self.versions = {x["id"]: x for x in plan["versions"]}
        if set(self.versions) != {"before", "after"}:
            raise QAError("before_after_versions_required")
        for value in self.versions.values():
            path = Path(value["apk"])
            digest = sha256(path)
            if digest != value["sha256"]:
                raise QAError("apk_sha256_mismatch")
        device_info = {key: self.device.shell("getprop", prop).strip() for key, prop in
            [("model", "ro.product.model"), ("android", "ro.build.version.release"),
             ("sdk", "ro.build.version.sdk"), ("abi", "ro.product.cpu.abi")]}
        write_json(out / "environment.json", {
            "profile": plan["profile"], "device": device_info, "physicalDevice": False,
            "source": "local FFmpeg synthetic H264/AAC witness, account max_connections=1",
            "network": "localhost through adb reverse; no provider/network throughput comparison",
            "versions": [{k: v for k, v in x.items() if k != "apk"} for x in self.versions.values()],
            "method": "Identical unmodified APKs; external ADB tap/D-pad + PNG screenshot observation",
            "controls": "Channel selection, fullscreen and back use touch on phone, D-pad/OK/Back on TV. Source form setup uses an ADB field tap and text injection on both profiles. A bounded failed D-pad path to the import Close banner permits an explicitly recorded setup-only tap and D-pad focus restoration. This does not prove D-pad-only import.",
            "firstImage": "First matching witness image, confirmed moving in a later image; reported as observed upper bound",
            "timingLimits": "Includes ADB injection and capture latency. No UIAutomator polling inside timed playback windows.",
            "audio": "Preview is muted. First sound is not measured by this image observer; a separate calibrated host-PCM qualification, if available, uses the voluntary fullscreen command as its origin.",
            "droppedFrames": "NOT_MEASURED: no decoder counter extraction from unchanged baseline",
            "profilerOrAppInstrumentation": False, "screenCaptureOverheadReported": True,
            "observerEffect": "Repeated PNG capture has nonzero overhead, especially with software emulation. Its measured duration is reported; negligible overhead is not assumed.",
            "harness_sha256": script_hashes(),
            "emulator_launch_requested": plan.get("emulator_launch_requested", {
                "cpu_backend": "unspecified; no acceleration claim", "renderer": "unspecified",
                "tcp_proxy": "local fixtures only", "udp_isolation": False}),
            "fixture_display_order": plan.get("fixture_display_order"),
            "host_resources_at_start": host_resource_snapshot(),
        })

    def state(self):
        return json.loads(self.stats.read_text())

    def quiet(self, timeout=8):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            if self.state().get("active") == 0:
                return
            time.sleep(.1)
        raise QAError("previous_stream_not_released")

    def require_full_catalogue(self):
        result = self.device.wait_catalogue_count(self.state().get("catalogueChannels"))
        if not result or not result["entire_catalogue_count_verified"]:
            raise QAError("full_catalogue_not_imported_before_measurement")
        return result

    def observe(self, action, roi, channel, prefix, allow_initial=False, before_selection=None):
        raw, _, _ = self.device.screenshot()
        frame = decode_png(raw, roi)
        if not allow_initial and witness_present(frame, channel)[0]:
            raise QAError("target_picture_present_before_selection")
        if before_selection is not None:
            before_selection()
        origin = time.monotonic_ns()
        action()
        injection_end = time.monotonic_ns()
        previous_nonmatch = 0.0
        candidate = None
        captures = []
        end = origin/1e9 + self.timeout
        while time.monotonic() < end:
            raw, start, finish = self.device.screenshot()
            frame = decode_png(raw, roi)
            good, distance = witness_present(frame, channel)
            start_ms, end_ms = (start-origin)/1e6, (finish-origin)/1e6
            captures.append({"start_ms": round(start_ms, 3), "end_ms": round(end_ms, 3),
                             "witness": good, "color_distance": distance})
            if good:
                if candidate is None:
                    candidate = (frame, raw, start_ms, end_ms, previous_nonmatch)
                elif motion_fraction(candidate[0], frame) >= MIN_MOTION:
                    (self.out / (prefix + "-first.png")).write_bytes(candidate[1])
                    (self.out / (prefix + "-moving.png")).write_bytes(raw)
                    write_json(self.out / (prefix + "-observations.json"), captures)
                    return {"status": "success", "ttff_observed_upper_ms": round(candidate[3], 3),
                            "timing_origin": "observer_start_after_previous_action" if allow_initial else "selection_command",
                            "last_no_frame_capture_start_ms": round(candidate[4], 3),
                            "observation_interval_width_ms": round(candidate[3]-candidate[4], 3),
                            "motion_confirmed_ms": round(end_ms, 3),
                            "input_command_ms": round((injection_end-origin)/1e6, 3),
                            "capture_count": len(captures),
                            "capture_median_ms": statistics.median(x["end_ms"]-x["start_ms"] for x in captures),
                            "audio_first_ms": None, "failure": None}
            else:
                previous_nonmatch = start_ms
                candidate = None
            time.sleep(float(self.plan.get("capture_pause_seconds", .08)))
        write_json(self.out / (prefix + "-observations.json"), captures)
        return {"status": "timeout", "ttff_observed_upper_ms": None,
                "timing_origin": "observer_start_after_previous_action" if allow_initial else "selection_command",
                "last_no_frame_capture_start_ms": round(previous_nonmatch, 3),
                "motion_confirmed_ms": None, "audio_first_ms": None,
                "capture_count": len(captures), "timeout_seconds": self.timeout,
                "failure": "no_verified_moving_witness_before_deadline"}

    def trial(self, version, scenario, repetition):
        prefix = f"{version}-{scenario}-{repetition:02d}"
        row = {"profile": self.plan["profile"], "version": version,
               "scenario": scenario, "repetition": repetition, "channel_id": "witness_B",
               "codec": "H264/AAC", "status": "setup_failed", "audio_first_ms": None,
               "timed_selection_executed": False, "cold_eligible": None,
               "selection_verified": None,
               "host_resources_before": host_resource_snapshot()}
        before = self.state()
        try:
            if scenario == "cold":
                idle = self.device.channel("QA Idle")
                self.device.choose((idle,), activate=False)
                time.sleep(.6)  # laisser finir la mémorisation de la ligne
                self.device.stop()
                self.quiet()
                before_launch_opens = self.state()["opens"]
                self.device.launch()
                self.device.group()
                # La ligne témoin invalide ne doit posséder aucun lecteur actif.
                self.device.choose((self.device.channel("QA Idle"),), activate=False)
                self.quiet()
                roi = self.device.preview_box("QA Idle")
            else:
                self.device.choose((self.device.channel("QA Witness A"),), activate=False)
                roi = self.device.preview_box("QA Witness A")
                warmup = self.observe(lambda: None, roi, "A", prefix + "-warmup", allow_initial=True)
                if warmup["status"] != "success":
                    raise QAError("warm_anchor_has_no_video")
            action = self.device.selection("QA Witness B")
            def qualify_temperature():
                # observe() takes its initial screenshot first; collect this
                # immediately before the timing origin so that startup opens
                # during that capture cannot hide from the cold guard.
                if scenario == "cold":
                    row["cold_preselection_stream_opens"] = self.state()["opens"]-before_launch_opens
                    row["cold_eligible"] = row["cold_preselection_stream_opens"] == 0
            def timed_action():
                row["timed_selection_executed"] = True
                action()
            row.update(self.observe(timed_action, roi, "B", prefix, before_selection=qualify_temperature))
            row["selection_after_observation"] = self.device.selection_state("QA Witness B")
            row["selection_verified"] = row["selection_after_observation"]["verified"]
            if not row["selection_verified"]:
                row.update(unqualified_observer_status=row["status"], status="observation_failed",
                           failure="input_selection_not_verified")
        except QAError as error:
            row.update(status="observation_failed" if row["timed_selection_executed"] else "setup_failed", failure=str(error))
        except Exception as error:
            row.update(status="harness_error", failure=type(error).__name__)
        after = self.state()
        row["host_resources_after"] = host_resource_snapshot()
        row["stream_opens"] = after["opens"]-before["opens"]
        row["overlap_refusals"] = after["rejectedOverlap"]-before["rejectedOverlap"]
        self.rows.append(row)
        with (self.out / "raw-results.jsonl").open("a") as f:
            f.write(json.dumps(row) + "\n")
        self.report()
        print(json.dumps({"trial": prefix, "status": row["status"],
                          "ttff_observed_upper_ms": row.get("ttff_observed_upper_ms"),
                          "failure": row.get("failure")}), flush=True)
        return row

    def report(self):
        summary = []
        for version in ("before", "after"):
            for scenario in self.plan.get("scenarios", ["cold", "warm"]):
                selected = [x for x in self.rows if x["version"] == version and x["scenario"] == scenario]
                eligible = [x for x in selected if x.get("selection_verified") is True
                    and (scenario != "cold" or x.get("cold_eligible") is True)]
                values = [x["ttff_observed_upper_ms"] for x in eligible if x["status"] == "success"]
                summary.append({"version": version, "scenario": scenario, "scheduled_cases": len(selected),
                    "planned_cases": int(self.plan.get("repetitions", 20)),
                    "not_executed_cases": sum(x["count"] for x in self.skipped
                        if x["version"] == version and x["scenario"] == scenario),
                    "timed_selection_attempts": sum(x.get("timed_selection_executed", False) for x in selected),
                    "successful_starts": sum(x["status"] == "success" for x in selected),
                    "eligible_timed_attempts": sum(x.get("timed_selection_executed", False) for x in eligible),
                    "eligible_successful_starts": len(values),
                    "eligible_timeouts": sum(x["status"] == "timeout" for x in eligible),
                    "cold_preheated_cases_excluded_from_latency": sum(x.get("cold_eligible") is False for x in selected),
                    "timeouts": sum(x["status"] == "timeout" for x in selected),
                    "setup_failures": sum(x["status"] == "setup_failed" for x in selected),
                    "harness_errors": sum(x["status"] in ("harness_error", "observation_failed") for x in selected),
                    "selection_verification_failures": sum(x.get("selection_verified") is False for x in selected),
                    "median_observed_upper_ms": statistics.median(values) if values else None,
                    "p95_nearest_rank_observed_upper_ms": nearest_rank(values, .95),
                    "latency_sample_n": len(values), "audio_first_ms": None,
                    "interpretation": "Latency only among successful starts; timeouts and setup failures excluded and separately counted"})
        write_json(self.out / "summary.json", {"profile": self.plan["profile"], "summary": summary,
            "not_executed_blocks": self.skipped})
        keys = sorted(set().union(*(row.keys() for row in self.rows))) if self.rows else []
        with (self.out / "raw-results.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            writer.writerows(self.rows)

    def run(self):
        repetitions = int(self.plan.get("repetitions", 20))
        block_size = int(self.plan.get("block_size", 5))
        if not (1 <= block_size <= repetitions <= 100):
            raise QAError("invalid_trial_counts")
        warm_unavailable = set()
        # Chaque paire de blocs couvre le même nombre de répétitions, en AB
        # puis BA alternés. Un changement de version réinstalle le paquet de
        # test ; il n'existe jamais deux lecteurs parallèles.
        for start in range(1, repetitions+1, block_size):
            block_number = (start-1)//block_size
            order = ("before", "after") if block_number % 2 == 0 else ("after", "before")
            for version in order:
                self.device.stop()
                self.quiet()
                self.device.install(Path(self.versions[version]["apk"]))
                self.device.import_source(self.source)
                imported = self.device.wait_catalogue_count(self.state().get("catalogueChannels"))
                imported.update(version=version, block=block_number,
                                preparation=self.device.import_preparation)
                with (self.out / "imports.jsonl").open("a") as f:
                    f.write(json.dumps(imported)+"\n")
                if not imported["entire_catalogue_count_verified"]:
                    raise QAError("full_catalogue_not_imported_before_trials")
                for scenario in self.plan.get("scenarios", ["cold", "warm"]):
                    for repetition in range(start, min(start+block_size, repetitions+1)):
                        if scenario == "warm" and version in warm_unavailable:
                            self.skipped.append({"version": version, "scenario": scenario,
                                "repetition": repetition, "count": 1,
                                "reason": "warm_anchor_unavailable_in_this_version",
                                "timed_selection_executed": False})
                            continue
                        row = self.trial(version, scenario, repetition)
                        if (scenario == "warm" and row.get("failure") == "warm_anchor_has_no_video"
                                and self.plan.get("stop_warm_after_unavailable_anchor", False)):
                            warm_unavailable.add(version)
                self.device.stop()
                self.quiet()
        self.report()

    def demo(self, version="after"):
        self.device.stop()
        self.quiet()
        self.device.install(Path(self.versions[version]["apk"]))
        self.device.import_source(self.source)
        self.require_full_catalogue()
        self.device.choose((self.device.channel("QA Idle"),), activate=False)
        roi = self.device.preview_box("QA Idle")
        remote = "/sdcard/emotion-witness-demo.mp4"
        recorder = subprocess.Popen(["adb", "-s", self.device.serial, "shell", "screenrecord",
            "--time-limit", "90", "--bit-rate", "3000000", remote],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        proof = {"profile": self.plan["profile"], "version": version, "syntheticOnly": True,
                 "audioRecorded": False}
        try:
            time.sleep(1)
            proof["preview"] = self.observe(self.device.selection("QA Witness B"), roi, "B", "demo-preview")
            if proof["preview"]["status"] != "success":
                raise QAError("demo_preview_not_playing")
            if self.device.profile == "tv":
                self.device.key("KEYCODE_DPAD_CENTER")
            else:
                self.device.choose(FULL)
            time.sleep(2)
            raw, _, _ = self.device.screenshot()
            width, height = Image.open(io.BytesIO(raw)).size
            full_roi = self.plan.get("fullscreen_roi", [0, 0, width, height])
            proof["fullscreen"] = self.observe(lambda: None, full_roi, "B", "demo-fullscreen", allow_initial=True)
            if proof["fullscreen"]["status"] != "success":
                raise QAError("demo_fullscreen_not_playing")
            self.device.key("KEYCODE_BACK")
            time.sleep(2)
            label = self.device.channel("QA Witness B")
            tree = self.device.wait((label,))
            node = self.device.matches(tree, (label,))[0]
            proof["sameChannelSelectedAfterBack"] = node.get("selected") == "true"
            proof["sameChannelFocusedAfterBack"] = node.get("focused") == "true" if self.device.profile == "tv" else None
            back_roi = self.device.preview_box("QA Witness B")
            proof["returnPreview"] = self.observe(lambda: None, back_roi, "B", "demo-return", allow_initial=True)
            time.sleep(2)
        except QAError as error:
            proof["failure"] = str(error)
        finally:
            proof["verdict"] = journey_verdict(proof.get("preview", {}).get("status"),
                proof.get("fullscreen", {}).get("status"), proof.get("returnPreview", {}).get("status"),
                proof.get("sameChannelSelectedAfterBack"), proof.get("sameChannelFocusedAfterBack"))
            self.device.shell("pkill", "-2", "screenrecord", check=False)
            try:
                recorder.wait(timeout=10)
            except subprocess.TimeoutExpired:
                recorder.terminate()
            self.device.adb("pull", remote, str(self.out / ("demo-"+self.plan["profile"]+".mp4")))
            self.device.shell("rm", "-f", remote)
            self.device.stop()
            write_json(self.out / "demo-proof.json", proof)
        return proof

    def soak(self):
        """Lecture plein écran de chaque APK et coupure du seul serveur témoin.

        Chaque capture vérifie une image réelle. Les interruptions plus
        courtes que l'intervalle d'observation restent inconnues ; les durées
        sont des intervalles observés et pas des événements de buffering.
        """
        duration = float(self.plan.get("soak_seconds", 600))
        sample_pause = float(self.plan.get("soak_capture_pause_seconds", 1))
        outage_at = float(self.plan.get("outage_at_seconds", 45))
        outage_for = float(self.plan.get("outage_seconds", 20))
        reports = []
        for version in ("before", "after"):
            self.device.stop()
            self.quiet()
            self.device.install(Path(self.versions[version]["apk"]))
            self.device.import_source(self.source)
            self.require_full_catalogue()
            self.device.choose((self.device.channel("QA Witness B"),), activate=False)
            if self.device.profile == "tv":
                self.device.key("KEYCODE_DPAD_CENTER")
            else:
                self.device.choose(FULL)
            time.sleep(1)
            raw, _, _ = self.device.screenshot()
            width, height = Image.open(io.BytesIO(raw)).size
            roi = self.plan.get("fullscreen_roi", [0, 0, width, height])
            readiness = self.observe(lambda: None, roi, "B", version+"-soak-ready", allow_initial=True)
            report = {"version": version, "profile": self.plan["profile"],
                      "requested_seconds": duration, "readiness": readiness,
                      "playback_mode": "fullscreen", "recovery_mode": "automatic_no_user_action",
                      "method": "External moving witness observation; decoder buffer events and dropped-frame counters not extracted from these unchanged APKs"}
            if readiness["status"] != "success":
                report["status"] = "not_executed_no_initial_video"
                reports.append(report)
                continue
            origin = time.monotonic()
            previous = None
            last_motion = 0.0  # readiness just proved real movement at the origin
            previous_present = False
            interruption = None
            interruptions, samples = [], []
            outage_started = outage_restored = None
            recovery_first = recovery_moving = None
            saw_interruption_during_outage = False
            interruption_open_at_restore = False
            preexisting_interruption_at_outage = None
            try:
                while time.monotonic() - origin < duration:
                    now = time.monotonic()-origin
                    if outage_started is None and now >= outage_at:
                        preexisting_interruption_at_outage = interruption is not None
                        write_json(self.control, {"offline": True})
                        outage_started = now
                    if outage_started is not None and outage_restored is None and now-outage_started >= outage_for:
                        write_json(self.control, {"offline": False})
                        outage_restored = now
                        interruption_open_at_restore = (not preexisting_interruption_at_outage and
                            interruption is not None and interruption.get("observed_during_controlled_outage", False))
                    raw, capture_start, capture_end = self.device.screenshot()
                    frame = decode_png(raw, roi)
                    present, _ = witness_present(frame, "B")
                    fraction = motion_fraction(previous, frame) if previous is not None and previous_present and present else None
                    t = capture_end/1e9-origin
                    moving = present and previous_present and fraction is not None and fraction >= MIN_MOTION
                    if moving:
                        if interruption is not None:
                            interruption.update(end_observed_seconds=t,
                                                observed_duration_seconds=t-interruption["start_observed_seconds"])
                            interruptions.append(interruption)
                            interruption = None
                        last_motion = t
                        if outage_restored is not None and interruption_open_at_restore and recovery_moving is None:
                            recovery_moving = t
                    elif not present or (previous is not None and t-last_motion >= 2*sample_pause):
                        if interruption is None:
                            interruption = {"start_observed_seconds": t,
                                            "last_moving_seconds": last_motion,
                                            "kind": "missing_witness" if not present else "no_observed_motion",
                                            "observed_during_controlled_outage": False}
                            (self.out / f"{version}-soak-interruption-{len(interruptions)+1}.png").write_bytes(raw)
                        if during_controlled_outage(capture_start/1e9-origin, outage_started, outage_restored):
                            saw_interruption_during_outage = True
                            interruption["observed_during_controlled_outage"] = True
                    if outage_restored is not None and interruption_open_at_restore and recovery_first is None and present:
                        recovery_first = t
                    samples.append({"t_seconds": round(t, 3), "witness": present,
                                    "motion_fraction": round(fraction, 5) if fraction is not None else None,
                                    "capture_ms": round((capture_end-capture_start)/1e6, 3)})
                    previous = frame
                    previous_present = present
                    time.sleep(sample_pause)
                if interruption is not None:
                    interruption.update(end_observed_seconds=None,
                                        observed_duration_seconds=None, ongoing_at_end=True)
                    interruptions.append(interruption)
                observed_seconds = time.monotonic()-origin
                stable_end = min(outage_at, outage_started if outage_started is not None else observed_seconds)
                stable_interruptions = []
                for item in interruptions:
                    start = item["start_observed_seconds"]
                    end = item.get("end_observed_seconds")
                    if start < stable_end:
                        clipped_end = min(end if end is not None else observed_seconds, stable_end)
                        stable_interruptions.append({
                            "start_observed_seconds": start,
                            "end_observed_seconds_within_window": clipped_end,
                            "observed_duration_seconds_within_window": max(0, clipped_end-start),
                            "continues_beyond_window": end is None or end > stable_end,
                            "kind": item["kind"]})
                report.update(status="completed", observed_seconds=observed_seconds,
                              observation_count=len(samples), interruptions=interruptions,
                              pre_controlled_outage_window={
                                  "start_seconds": 0, "end_seconds": stable_end,
                                  "requested_seconds": outage_at,
                                  "complete": stable_end >= outage_at,
                                  "deliberate_network_interruption": False,
                                  "observation_count": sum(s["t_seconds"] <= stable_end for s in samples),
                                  "observed_interruptions": stable_interruptions,
                                  "observed_interruption_total_seconds": sum(
                                      x["observed_duration_seconds_within_window"] for x in stable_interruptions),
                                  "interpretation": "Only this pre-outage window describes the requested steady-source ten minutes; screenshot sampling may miss brief interruptions."},
                              post_restore_window={"start_seconds": outage_restored,
                                                   "end_seconds": observed_seconds},
                              controlled_source_outage={"start_seconds": outage_started,
                                  "restored_seconds": outage_restored,
                                  "visible_interruption_observed": saw_interruption_during_outage,
                                  "interruption_still_open_at_restore": interruption_open_at_restore,
                                  "preexisting_interruption_at_outage": preexisting_interruption_at_outage,
                                  "recovery_timing_qualification": "preexisting_interruption" if preexisting_interruption_at_outage
                                      else "eligible" if interruption_open_at_restore else "no_matching_interruption_open_at_restore",
                                  "first_picture_seen_after_restore_seconds": recovery_first,
                                  "first_motion_after_restore_seconds": recovery_moving,
                                  "observed_resume_ms": (recovery_moving-outage_restored)*1000
                                      if recovery_moving is not None and outage_restored is not None else None,
                                  "interpretation": "If no visible interruption occurred, buffered playback continued: do not claim a recovery latency"},
                              dropped_frames=None, audio_interruptions=None,
                              sample_limit="Brief interruptions between screenshots are not observed; this is emulator playback, not physical TV fluidity")
            finally:
                write_json(self.control, {"offline": False})
                self.device.stop()
                write_json(self.out / (version+"-soak-observations.json"), samples)
            reports.append(report)
            write_json(self.out / "soak-summary.json", reports)
        write_json(self.out / "soak-summary.json", reports)

    def ui_metrics(self):
        """Latence visuelle d'une sélection et statistiques fenêtre Android.

        Les framestats Android ne mesurent pas les images perdues du lecteur
        vidéo et n'exposent pas nécessairement toutes les trames Flutter.
        Chaque absence de compteur demeure une absence, jamais un zéro.
        """
        count = int(self.plan.get("ui_repetitions", 20))
        results = []
        for version in ("before", "after"):
            self.device.stop()
            self.quiet()
            self.device.install(Path(self.versions[version]["apk"]))
            import_start = time.monotonic()
            self.device.import_source(self.source)
            imported = self.require_full_catalogue()
            preparation_ms = (time.monotonic()-import_start)*1000
            # Cette durée inclut formulaire et sondages : aucun renommage en
            # « vitesse d'import » ou en durée du parseur ne serait correct.
            data = {"profile": self.plan["profile"], "version": version,
                    "source_form_and_import_observed_ms": preparation_ms,
                    "import_timing_limit": "Includes UI form entry and UIAutomator polling; not parser time or pure import latency",
                    "selections": [], "videoDroppedFrames": None}
            data["import_count"] = imported
            self.device.shell("dumpsys", "gfxinfo", PACKAGE, "reset")
            for repetition in range(1, count+1):
                try:
                    self.device.choose((self.device.channel("QA Idle"),), activate=False)
                    label = self.device.channel("QA Witness B")
                    tree = self.device.wait((label,))
                    target = self.device.matches(tree, (label,))[0]
                    box = self.device.bounds(target)
                    # Cadre de la ligne seule : la vidéo native animée à
                    # droite ne peut pas produire un faux résultat d'UI.
                    action = self.device.selection("QA Witness B")
                    before_raw, _, _ = self.device.screenshot()
                    before_image = Image.open(io.BytesIO(before_raw)).convert("RGB")
                    before_pixels = np.asarray(before_image.crop(box).resize((160, 40)), dtype=np.int16)
                    origin = time.monotonic_ns()
                    action()
                    observation = {"repetition": repetition, "status": "timeout", "response_upper_ms": None}
                    while (time.monotonic_ns()-origin)/1e9 < 8:
                        raw, begin, end = self.device.screenshot()
                        pixels = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB").crop(box).resize((160, 40)), dtype=np.int16)
                        changed = float(np.mean(np.max(np.abs(pixels-before_pixels), axis=2) > 16))
                        if changed > .025:
                            observation.update(status="visual_change_observed", response_upper_ms=(end-origin)/1e6,
                                               capture_ms=(end-begin)/1e6, changed_fraction=changed)
                            break
                    # Vérification sémantique faite APRÈS le chrono.
                    tree = self.device.wait((label,))
                    node = self.device.matches(tree, (label,))[0]
                    observation["target_selected_after"] = node.get("selected") == "true"
                    observation["target_focused_after"] = node.get("focused") == "true" if self.device.profile == "tv" else None
                    if not observation["target_selected_after"]:
                        observation.update(status="wrong_selection", response_upper_ms=None)
                except QAError as error:
                    observation = {"repetition": repetition, "status": "setup_failed", "failure": str(error)}
                data["selections"].append(observation)
                print(json.dumps({"ui": version, "repetition": repetition, "status": observation["status"]}), flush=True)
            # Aller-retour de sélection rapide dans la liste ; pas d'XML
            # entre les commandes, puis contrôle de la ligne B attendue.
            try:
                labels = [self.device.channel("QA Witness A"), self.device.channel("QA Witness B")]
                self.device.choose((labels[1],), activate=False)
                tree = self.device.wait((labels[0],))
                boxes = [self.device.bounds(self.device.matches(tree, (label,))[0]) for label in labels]
                if self.device.profile == "tv":
                    outward = self.device.direction(boxes[1], boxes[0])
                    inward = self.device.direction(boxes[0], boxes[1])
                    pair = f"input keyevent KEYCODE_DPAD_{outward}; input keyevent KEYCODE_DPAD_{inward}"
                else:
                    points = [self.device.center(box) for box in boxes]
                    pair = f"input tap {points[0][0]} {points[0][1]}; input tap {points[1][0]} {points[1][1]}"
                before_stats = self.state()
                start = time.monotonic()
                self.device.shell("sh", "-c", "i=0; while [ $i -lt 20 ]; do " + pair + "; i=$((i+1)); done", timeout=60)
                elapsed = time.monotonic()-start
                tree = self.device.wait((labels[1],))
                node = self.device.matches(tree, (labels[1],))[0]
                after_stats = self.state()
                data["rapid_navigation"] = {"commands": 40, "elapsed_ms": elapsed*1000,
                    "mean_command_interval_ms": elapsed*1000/40,
                    "returned_to_expected_selected_channel": node.get("selected") == "true",
                    "expected_focus_retained": node.get("focused") == "true" if self.device.profile == "tv" else None,
                    "overlap_refusals": after_stats["rejectedOverlap"]-before_stats["rejectedOverlap"],
                    "scope": "Two adjacent synthetic channels; no claim about large-list scrolling"}
            except QAError as error:
                data["rapid_navigation"] = {"status": "not_completed", "failure": str(error)}
            total_channels = self.state().get("catalogueChannels", 3)
            if total_channels > 3:
                try:
                    tree = self.device.tree()
                    all_labels = []
                    for node in tree.iter("node"):
                        for label in self.device.text(node).splitlines():
                            match = re.fullmatch(r"(?:toutes les chaines|all channels)\s*·\s*(\d+)", norm(label))
                            if match:
                                all_labels.append((label, int(match.group(1))))
                    if not all_labels or all_labels[0][1] != total_channels:
                        raise QAError("full_import_count_not_verified")
                    self.device.choose((all_labels[0][0],))
                    raw, _, _ = self.device.screenshot()
                    width, height = Image.open(io.BytesIO(raw)).size
                    scroll_result = {"catalogue_count_verified": total_channels, "panels": []}
                    for panel, x in [("groups", int(width*.11)), ("channels", int(width*.35))]:
                        if self.device.profile == "phone":
                            down = f"input swipe {x} {int(height*.80)} {x} {int(height*.30)} 250"
                            up = f"input swipe {x} {int(height*.30)} {x} {int(height*.80)} 250"
                        else:
                            if panel == "groups":
                                self.device.choose((all_labels[0][0],), activate=False)
                            else:
                                self.device.choose((all_labels[0][0],))
                                self.device.key("KEYCODE_DPAD_RIGHT")
                            down, up = "input keyevent KEYCODE_DPAD_DOWN", "input keyevent KEYCODE_DPAD_UP"
                        start = time.monotonic()
                        self.device.shell("sh", "-c", "i=0; while [ $i -lt 12 ]; do " + down +
                            "; i=$((i+1)); done", timeout=90)
                        elapsed = time.monotonic()-start
                        middle_tree = self.device.tree()
                        middle_labels = sorted({self.device.text(n).splitlines()[0] for n in middle_tree.iter("node")
                            if self.device.bounds(n) and self.device.text(n).strip() and
                            re.match(r"(?:qa group |emotion witness|chaine \d+|channel \d+)", norm(self.device.text(n)))})
                        raw, _, _ = self.device.screenshot()
                        (self.out / f"{version}-scroll-{panel}-middle.png").write_bytes(raw)
                        start = time.monotonic()
                        self.device.shell("sh", "-c", "i=0; while [ $i -lt 12 ]; do " + up +
                            "; i=$((i+1)); done", timeout=90)
                        elapsed += time.monotonic()-start
                        tree = self.device.tree()
                        focused = [n for n in tree.iter("node") if n.get("focused") == "true" and self.device.bounds(n)]
                        alive = bool(self.device.shell("pidof", PACKAGE).strip())
                        scroll_result["panels"].append({"panel": panel, "commands": 24,
                            "elapsed_ms": elapsed*1000, "process_alive_after": alive,
                            "visible_synthetic_labels_after_down_scroll": middle_labels,
                            "visible_focus_after": bool(focused) if self.device.profile == "tv" else None})
                    data["large_catalogue_scroll"] = scroll_result
                except QAError as error:
                    data["large_catalogue_scroll"] = {"status": "not_completed", "failure": str(error)}
            else:
                data["large_catalogue_scroll"] = {"status": "not_executed", "reason": "Fixture has three channels; no large-list responsiveness claim"}
            raw_stats = self.device.shell("dumpsys", "gfxinfo", PACKAGE, "framestats")
            (self.out / (version+"-gfxinfo.txt")).write_text(raw_stats)
            frames, input_samples = [], []
            header = None
            for line in raw_stats.splitlines():
                if line.startswith("Flags,IntendedVsync,"):
                    header = line.rstrip(",").split(",")
                    continue
                if header and re.match(r"^\d+,\d+,", line):
                    values = line.rstrip(",").split(",")
                    if len(values) != len(header):
                        continue
                    row = dict(zip(header, values))
                    try:
                        begin, finish = int(row["IntendedVsync"]), int(row["FrameCompleted"])
                        if int(row["Flags"]) == 0 and 0 < begin < finish < 10**18:
                            frames.append((finish-begin)/1e6)
                            input_time = int(row.get("NewestInputEvent", "0"))
                            if begin-1_000_000_000 < input_time <= finish:
                                input_samples.append((finish-input_time)/1e6)
                    except (ValueError, KeyError):
                        continue
            values = [x["response_upper_ms"] for x in data["selections"] if x.get("response_upper_ms") is not None]
            data["selection_summary"] = {"n": len(values), "attempts": count,
                    "median_observed_response_upper_ms": statistics.median(values) if values else None,
                    "p95_nearest_rank_observed_response_upper_ms": nearest_rank(values, .95),
                    "method_limit": "External capture upper bound including ADB command latency; not a native input-latency event"}
            data["android_window_frame_stats"] = {"frame_count": len(frames),
                    "median_ms": statistics.median(frames) if frames else None,
                    "p95_ms": nearest_rank(frames, .95), "p99_ms": nearest_rank(frames, .99),
                    "input_to_frame_completion_samples": len(input_samples),
                    "input_to_frame_completion_p95_ms": nearest_rank(input_samples, .95),
                    "coverage": "Android window rendering statistics; Flutter/native video coverage may be partial; no physical-TV claim"}
            results.append(data)
            write_json(self.out / "ui-summary.json", results)
            self.device.stop()
        return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--demo-only", action="store_true")
    parser.add_argument("--soak-only", action="store_true")
    parser.add_argument("--ui-only", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    benchmark = None
    try:
        benchmark = Benchmark(json.loads(args.plan.read_text()), args.out)
        if sum((args.demo_only, args.soak_only, args.ui_only)) > 1:
            raise QAError("select_one_run_mode")
        if args.demo_only:
            benchmark.demo()
        elif args.soak_only:
            benchmark.soak()
        elif args.ui_only:
            benchmark.ui_metrics()
        else:
            benchmark.run()
    except QAError as error:
        args.out.mkdir(parents=True, exist_ok=True)
        write_json(args.out / "harness-stop.json", {"status": "blocked", "reason": str(error)})
        print(json.dumps({"status": "blocked", "reason": str(error)}), flush=True)
        raise SystemExit(2)
    finally:
        if benchmark is not None:
            benchmark.device.stop()


if __name__ == "__main__":
    main()
