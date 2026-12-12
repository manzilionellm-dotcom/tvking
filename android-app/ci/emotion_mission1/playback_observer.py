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
    """Observateur de pixels réutilisé sans les orchestrations Test7/Test9."""
    def __init__(self, device, out, timeout=25):
        self.device, self.out, self.timeout = device, Path(out), timeout
        self.out.mkdir(parents=True, exist_ok=True)
        self.plan = {"capture_pause_seconds": .10}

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
                            "origin_monotonic_ns": origin,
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
                "origin_monotonic_ns": origin,
                "timing_origin": "observer_start_after_previous_action" if allow_initial else "selection_command",
                "last_no_frame_capture_start_ms": round(previous_nonmatch, 3),
                "motion_confirmed_ms": None, "audio_first_ms": None,
                "capture_count": len(captures), "timeout_seconds": self.timeout,
                "failure": "no_verified_moving_witness_before_deadline"}

