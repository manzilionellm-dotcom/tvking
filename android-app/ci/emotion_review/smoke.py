#!/usr/bin/env python3
"""Parcours de revue sur un émulateur jetable, avec preuves de chaque résultat.

Aucun hook de test n'est compilé dans l'APK. Les erreurs de stockage sont
simulées uniquement dans les préférences privées de CET émulateur, après les
parcours normaux. Une capture ou un processus vivant, seuls, ne valent pas une
preuve d'accueil : les contrôles attendent des commandes visibles précises.
"""

import argparse
import io
import json
import os
import re
import subprocess
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

PACKAGE = "com.manzilionellm.tvking.emotionreview2"
PLAYLIST_URL = "http://127.0.0.1:18472/emotion-authorized.m3u"
ADD = ("Add an M3U list", "Ajouter une liste M3U")
MENU = (
    ("Live", "Direct"),
    ("Movies", "Films"),
    ("TV Series", "Series", "Séries"),
    # « Sport » désigne le dock existant ; le raccourci fixe est « Sports ».
    ("Sports",),
    ("My playlists", "Mes listes", "Mes playlists"),
)
LOCKED = ("App locked", "Application verrouillée", "Appli verrouillée")
RETRY = ("Try again", "Réessayer")
LOCK_ERROR = (
    "Could not read the lock setting.",
    "Impossible de lire le réglage de verrouillage.",
)


def normal(value):
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(c))


class NotExecuted(RuntimeError):
    """Capacité de l'image absente, distincte d'un succès ou d'un bug de l'app."""


class Smoke:
    def __init__(self, serial, out, profile):
        if not serial.startswith("emulator-"):
            raise RuntimeError("Ce script refuse un appareil physique")
        self.serial, self.out, self.profile = serial, out, profile
        self.results = []
        self.component = ""
        self.last_pid = ""
        self.case_pids = set()
        self.action_number = 0
        self.accessibility_number = 0
        self.trace_touches = os.environ.get("EMOTION_QA_TOUCH_TRACE") == "1"
        self.touch_videos = []
        if self.adb("shell", "getprop", "ro.kernel.qemu").strip() != "1":
            raise RuntimeError("L'appareil n'est pas un émulateur")
        self.root_shell = self.adb("shell", "id", "-u").strip() == "0"
        self.ethernet_help = "" if self.root_shell else self.adb(
            "shell", "cmd", "ethernet", "help", check=False)

    def adb(self, *args, check=True, binary=False, timeout=30):
        proc = subprocess.run(["adb", "-s", self.serial, *args],
                              capture_output=True, timeout=timeout)
        if check and proc.returncode:
            raise RuntimeError(f"adb {args[0]} a échoué ({proc.returncode}): "
                               + proc.stderr.decode(errors="replace")[-500:])
        return proc.stdout if binary else proc.stdout.decode(errors="replace")

    def key(self, key):
        self.adb("shell", "input", "keyevent", key)
        time.sleep(0.35)

    def tree(self, compressed=True):
        last = ""
        ui_path = "/sdcard/emotion-review-ui.xml" if compressed else "/sdcard/emotion-review-ui-full.xml"
        for attempt in range(1, 4):
            diagnostic = {"unixSeconds": round(time.time(), 3), "attempt": attempt,
                          "compressed": compressed}
            try:
                # UIAutomator peut signaler une absence d'état stable sans
                # échouer le processus. Supprimer l'ancien XML empêche de
                # présenter l'écran précédent comme un état courant.
                self.adb("shell", "rm", "-f", ui_path)
                proc = subprocess.run(
                    ["adb", "-s", self.serial, "shell", "uiautomator",
                     "dump", *(["--compressed"] if compressed else []), ui_path],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
                message = proc.stdout.decode(errors="replace")
                diagnostic.update(exitCode=proc.returncode, output=message[-1200:])
                if proc.returncode or "dumped to:" not in message:
                    raise RuntimeError("UIAutomator n'a pas produit un nouvel XML: " + message[-500:])
                raw = self.adb("shell", "cat", ui_path)
                root = ET.fromstring(raw)
                diagnostic["status"] = "fresh"
                return root, raw
            except (RuntimeError, ET.ParseError, subprocess.TimeoutExpired) as e:
                last = str(e)
                diagnostic.update(status="failed", error=last[-1200:])
                time.sleep(1)
            finally:
                with (self.out / "uiautomator-dumps.jsonl").open("a") as log:
                    log.write(json.dumps(diagnostic, ensure_ascii=False) + "\n")
        raise RuntimeError("Arbre accessible non lisible: " + last)

    def tree_for_labels(self, labels):
        root, raw = self.tree()
        if self.matching(root, labels):
            return root, raw
        self.require_alive()
        # Le XML compressé peut omettre des nœuds visibles. Comparer deux
        # lectures fraîches et conserver la capture : ne pas remplacer la
        # destination attendue par un simple texte de catalogue plus large.
        self.accessibility_number += 1
        prefix = f"accessibility-{self.accessibility_number:03d}"
        (self.out / f"{prefix}-compressed.xml").write_text(raw)
        if self.accessibility_number <= 20:
            (self.out / f"{prefix}-before-full.png").write_bytes(
                self.adb("exec-out", "screencap", "-p", binary=True))
        full, full_raw = self.tree(compressed=False)
        self.require_alive()
        (self.out / f"{prefix}-full.xml").write_text(full_raw)
        event = {"comparison": prefix, "labels": labels,
                 "compressed": self.screen_signature(root),
                 "uncompressed": self.screen_signature(full),
                 "exactMatchInFull": bool(self.matching(full, labels)),
                 "unixSeconds": round(time.time(), 3)}
        with (self.out / "accessibility-comparisons.jsonl").open("a") as log:
            log.write(json.dumps(event, ensure_ascii=False) + "\n")
        print(json.dumps({"uiAccessibility": event}, ensure_ascii=False), flush=True)
        # Le résultat non compressé doit satisfaire exactement les mêmes
        # libellés et bornes que le résultat compressé pour être utilisable.
        return full, full_raw

    @staticmethod
    def node_text(node):
        return "\n".join(filter(None, (node.get("text"), node.get("content-desc"))))

    def matching(self, root, labels):
        wanted = {normal(value) for value in labels}
        candidates = []
        for node in root.iter("node"):
            lines = {normal(v.strip()) for v in self.node_text(node).splitlines()}
            if wanted.intersection(lines) and self.bounds(node):
                candidates.append(node)
        # Le libellé d'un bouton peut aussi apparaître dans un parent fusionné.
        return sorted(candidates, key=lambda n: (
            n.get("clickable") != "true", len(self.node_text(n))))

    @staticmethod
    def bounds(node):
        values = list(map(int, re.findall(r"-?\d+", node.get("bounds", ""))))
        if len(values) != 4 or values[2] <= values[0] or values[3] <= values[1]:
            return None
        return tuple(values)

    @staticmethod
    def center(bounds):
        return ((bounds[0] + bounds[2]) // 2, (bounds[1] + bounds[3]) // 2)

    def capture(self, name, include_xml=True):
        (self.out / f"{name}.png").write_bytes(
            self.adb("exec-out", "screencap", "-p", binary=True))
        if not include_xml:
            return None
        root, raw = self.tree()
        (self.out / f"{name}.xml").write_text(raw)
        return root

    def wait_labels(self, labels, timeout=35):
        deadline = time.monotonic() + timeout
        last = ""
        while time.monotonic() < deadline:
            root, _ = self.tree_for_labels(labels)
            self.require_alive()
            if self.matching(root, labels):
                return root
            last = " | ".join(self.node_text(n) for n in root.iter("node"))[-600:]
            if not self.adb("shell", "pidof", PACKAGE, check=False).strip():
                raise RuntimeError("Le processus Android s'est arrêté")
            time.sleep(1.5)
        raise RuntimeError(f"Écran attendu absent ({'/'.join(labels)}), visible: {last}")

    def catalogue_candidates(self, root, labels):
        candidates = self.matching(root, labels)
        if self.profile != "phone":
            return candidates
        # L'XML Flutter inclut parfois une carte recouverte par le dock.
        # Un lecteur humain la fait défiler avant de toucher son centre ;
        # ne pas cliquer le bouton du dock qui la recouvre à cet endroit.
        nodes = [n for n in root.iter("node") if self.bounds(n)]
        height = max((self.bounds(n)[3] for n in nodes), default=0)
        dock_labels = ("Home", "Accueil", "Favorites", "Favoris", "Sport",
                       "Search", "Rechercher", "Add", "Ajouter")
        dock = [n for n in self.matching(root, dock_labels)
                if n.get("clickable") == "true" and self.bounds(n)[1] > height * 0.65]
        if len(dock) < 3:
            return candidates
        cutoff = min(self.bounds(n)[1] for n in dock) - 8
        return [n for n in candidates if self.center(self.bounds(n))[1] < cutoff]

    def reveal_target(self, labels):
        # Recherche réservée au catalogue et aux détails média. Elle ne sert
        # jamais à prouver le démarrage, le menu fixe ou la sortie du verrou.
        controls = (["DOWN"] * 10 + ["UP"] * 4) if self.profile == "tv" else (["DOWN"] * 6 + ["UP"] * 2)
        size = self.adb("shell", "wm", "size")
        matches = re.findall(r"(\d+)x(\d+)", size)
        if not matches:
            raise RuntimeError("Dimensions du viewport indisponibles pour le catalogue")
        width, height = map(int, matches[-1])
        for attempt in range(len(controls) + 1):
            self.require_alive()
            root, _ = self.tree_for_labels(labels)
            if self.catalogue_candidates(root, labels):
                return root
            packages = {n.get("package") for n in root.iter("node")}
            if PACKAGE not in packages:
                raise RuntimeError("Recherche catalogue : l'application a quitté le premier plan")
            if attempt == len(controls):
                break
            direction = controls[attempt]
            event = {"method": "catalogue-reveal", "labels": labels,
                     "attempt": attempt + 1, "direction": direction,
                     "screen": self.screen_signature(root),
                     "unixSeconds": round(time.time(), 3)}
            if self.profile == "phone":
                # Zone centrale sous le menu fixe et au-dessus du dock.
                x = width // 2
                upper, lower = int(height * 0.42), int(height * 0.79)
                start, end = (lower, upper) if direction == "DOWN" else (upper, lower)
                event.update(control="swipe", coordinates=[x, start, x, end])
            else:
                event.update(control="dpad", key="KEYCODE_DPAD_" + direction)
            with (self.out / "actions.jsonl").open("a") as log:
                log.write(json.dumps(event, ensure_ascii=False) + "\n")
            print(json.dumps({"uiSearch": event}, ensure_ascii=False), flush=True)
            if self.profile == "phone":
                self.adb("shell", "input", "swipe", str(x), str(start), str(x), str(end), "450")
                time.sleep(0.6)
            else:
                self.key("KEYCODE_DPAD_" + direction)
        raise RuntimeError("Cible catalogue absente après recherche bornée : " + "/".join(labels))

    def select(self, labels, reveal=False):
        root = self.reveal_target(labels) if reveal else self.wait_labels(labels, timeout=12)
        targets = self.catalogue_candidates(root, labels) if reveal else self.matching(root, labels)
        target = targets[0]
        self.action_number += 1
        action = {"action": self.action_number, "labels": labels,
                  "target": self.node_text(target), "bounds": self.bounds(target),
                  "unixSeconds": round(time.time(), 3), "profile": self.profile}
        if self.profile == "phone":
            x, y = self.center(self.bounds(target))
            action.update(method="tap", coordinates=[x, y])
            with (self.out / "actions.jsonl").open("a") as log:
                log.write(json.dumps(action, ensure_ascii=False) + "\n")
            print(json.dumps({"uiAction": action["action"], "method": "tap",
                              "labels": labels, "coordinates": [x, y],
                              "before": self.screen_signature(root)},
                             ensure_ascii=False), flush=True)
            # Conserver l'état AVANT l'action d'ajout : une absence de feuille
            # doit pouvoir être distinguée d'un clic sur un nœud mal placé.
            if labels == ADD:
                (self.out / f"action-{self.action_number:03d}-before-add.png").write_bytes(
                    self.adb("exec-out", "screencap", "-p", binary=True))
                (self.out / f"action-{self.action_number:03d}-before-add.xml").write_bytes(
                    ET.tostring(root, encoding="utf-8"))
            if labels == ADD:
                self.start_touch_video()
            self.adb("shell", "input", "tap", str(x), str(y))
            time.sleep(0.6)
            if labels == ADD:
                after = self.capture(f"action-{self.action_number:03d}-after-add")
                print(json.dumps({"uiAction": action["action"],
                                  "after": self.screen_signature(after)},
                                 ensure_ascii=False), flush=True)
            return
        # Sur Android TV, l'activation doit réellement passer par D-pad + OK.
        # Aucune substitution silencieuse par un clic souris/tactile.
        history = set()
        last_direction = ""
        missing_count = 0
        for attempt in range(32):
            root, _ = self.tree_for_labels(labels)
            matches = self.matching(root, labels)
            self.require_alive()
            if not matches:
                missing_count += 1
                if missing_count == 1:
                    (self.out / f"action-{self.action_number:03d}-target-lost.xml").write_bytes(
                        ET.tostring(root, encoding="utf-8"))
                    (self.out / f"action-{self.action_number:03d}-target-lost.png").write_bytes(
                        self.adb("exec-out", "screencap", "-p", binary=True))
                packages = {n.get("package") for n in root.iter("node")}
                if PACKAGE not in packages:
                    raise RuntimeError("D-pad: l'application n'est plus au premier plan")
                if missing_count > 6:
                    raise RuntimeError("D-pad: cible absente après 6 recherches bornées")
                # Une cible peut quitter le viewport pendant le défilement.
                # Revenir par les flèches seulement, sans activer un autre élément.
                opposite = {"UP": "DOWN", "DOWN": "UP", "LEFT": "RIGHT", "RIGHT": "LEFT"}
                direction = opposite.get(last_direction, "UP") if missing_count == 1 else (
                    "UP" if missing_count <= 3 else "DOWN")
                self.trace_direction(attempt, direction, root, None, None, missing=True)
                self.key("KEYCODE_DPAD_" + direction)
                last_direction = direction
                continue
            target = matches[0]
            focused = [n for n in root.iter("node")
                       if n.get("focused") == "true" and self.bounds(n)]
            if focused:
                current = focused[-1]
                if self.bounds(current) == self.bounds(target) or any(
                    normal(v) == normal(line.strip())
                    for v in labels for line in self.node_text(current).splitlines()
                ):
                    action.update(method="dpad-center", focusBounds=self.bounds(current),
                                  focusText=self.node_text(current), directions=attempt)
                    with (self.out / "actions.jsonl").open("a") as log:
                        log.write(json.dumps(action, ensure_ascii=False) + "\n")
                    print(json.dumps({"uiAction": action["action"],
                                      "method": "dpad-center", "labels": labels,
                                      "directions": attempt,
                                      "before": self.screen_signature(root)},
                                     ensure_ascii=False), flush=True)
                    if labels == ADD:
                        self.start_touch_video()
                    self.key("KEYCODE_DPAD_CENTER")
                    if labels == ADD:
                        after = self.capture(f"action-{self.action_number:03d}-after-add")
                        print(json.dumps({"uiAction": action["action"],
                                          "after": self.screen_signature(after)},
                                         ensure_ascii=False), flush=True)
                    return
                direction = self.dpad_direction(self.bounds(current), self.bounds(target))
                state = (self.bounds(current), direction)
                if state in history:
                    direction = ("DOWN", "RIGHT", "UP", "LEFT")[attempt % 4]
                history.add(state)
            else:
                direction = "DOWN" if attempt % 2 == 0 else "RIGHT"
            self.trace_direction(attempt, direction, root, focused[-1] if focused else None, target)
            self.key("KEYCODE_DPAD_" + direction)
            last_direction = direction
        raise RuntimeError("D-pad: focus non atteint pour " + "/".join(labels))

    @staticmethod
    def dpad_direction(current, target):
        # Une commande pleine largeur sous le focus s'atteint par Bas, même
        # si son centre est très éloigné horizontalement (capture TV réelle).
        ax0, ay0, ax1, ay1 = current
        bx0, by0, bx1, by1 = target
        horizontal_overlap = max(ax0, bx0) < min(ax1, bx1)
        vertical_overlap = max(ay0, by0) < min(ay1, by1)
        if horizontal_overlap and ay1 <= by0:
            return "DOWN"
        if horizontal_overlap and by1 <= ay0:
            return "UP"
        if vertical_overlap and ax1 <= bx0:
            return "RIGHT"
        if vertical_overlap and bx1 <= ax0:
            return "LEFT"
        cx, cy = Smoke.center(current)
        tx, ty = Smoke.center(target)
        return ("RIGHT" if tx > cx else "LEFT") if abs(tx-cx) > abs(ty-cy) else (
            "DOWN" if ty > cy else "UP")

    def trace_direction(self, attempt, direction, root, focused, target, missing=False):
        event = {"uiAction": self.action_number, "method": "dpad-direction",
                 "attempt": attempt, "key": direction, "targetMissing": missing,
                 "focusBounds": self.bounds(focused) if focused is not None else None,
                 "targetBounds": self.bounds(target) if target is not None else None,
                 "screen": self.screen_signature(root), "unixSeconds": round(time.time(), 3)}
        with (self.out / "actions.jsonl").open("a") as log:
            log.write(json.dumps(event, ensure_ascii=False) + "\n")
        print(json.dumps(event, ensure_ascii=False), flush=True)

    def require_alive(self):
        pid = self.adb("shell", "pidof", PACKAGE, check=False).strip().split(" ")[0]
        if not pid.isdigit():
            raise RuntimeError("Le processus Android s'est arrêté (dernier PID " + (self.last_pid or "inconnu") + ")")
        self.last_pid = pid
        self.case_pids.add(pid)
        return pid

    def process_diagnostics(self, name):
        # Les sorties système restent celles de cet AVD éphémère et de l'app.
        # exit-info distingue notamment ANR, manque de mémoire et arrêt explicite.
        info = self.adb("shell", "dumpsys", "activity", "exit-info", PACKAGE, check=False)
        (self.out / f"{name}-exit-info.txt").write_text(info)
        system = self.adb("logcat", "-d", "-b", "system", "-b", "events", "-v", "threadtime", check=False)
        pids = self.case_pids | ({self.last_pid} if self.last_pid else set())
        rows = [line for line in system.splitlines()
                if "emotionreview" in line or any(re.search(r"\b" + pid + r"\b", line) for pid in pids)
                or re.search(r"\b(?:lmkd|tombstoned)\b", line)]
        (self.out / f"{name}-system-lifecycle.txt").write_text("\n".join(rows[-1000:]) + "\n")

    def start_touch_video(self):
        if not self.trace_touches:
            return
        name = f"action-{self.action_number:03d}-add"
        remote = f"/sdcard/emotion-review-{name}.mp4"
        size = "1280x720" if self.profile == "tv" else "720x1280"
        proc = subprocess.Popen(
            ["adb", "-s", self.serial, "shell", "screenrecord", "--time-limit", "12",
             "--bit-rate", "2000000", "--size", size, remote],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.touch_videos.append((name, remote, proc))
        # Attendre le démarrage de l'encodeur avant d'injecter le geste.
        time.sleep(0.8)

    def collect_touch_videos(self):
        errors = []
        for name, remote, proc in self.touch_videos:
            try:
                output, _ = proc.communicate(timeout=20)
                (self.out / f"{name}-screenrecord.txt").write_bytes(output)
                if proc.returncode:
                    raise RuntimeError(f"screenrecord: code {proc.returncode}")
                self.adb("pull", remote, str(self.out / f"{name}.mp4"))
                self.adb("shell", "rm", "-f", remote)
            except Exception as error:
                if proc.poll() is None:
                    proc.kill()
                errors.append(f"{name}: {error}")
        self.touch_videos = []
        return errors

    def screen_signature(self, root):
        # Journal live limité aux libellés connus : ni URL saisie, ni contenu
        # des préférences, ni identifiant de panel n'est imprimé dans Actions.
        known = ADD + tuple(label for pair in MENU for label in pair) + LOCKED + RETRY + LOCK_ERROR + (
            "M3U URL", "URL M3U", "Load my channels", "Charger mes chaînes",
            "Emotion QA Direct", "Emotion QA Film", "Emotion QA Serie",
        )
        return [label for label in known if self.matching(root, (label,))]

    def launch(self):
        self.adb("shell", "am", "force-stop", PACKAGE)
        self.adb("shell", "am", "start", "-W", "-n", self.component)
        self.require_alive()

    def ready(self):
        # La liste vide donne l'ajout M3U ; le catalogue chargé donne le menu.
        return self.wait_labels(ADD + MENU[4], timeout=45)

    def network(self, enabled):
        if not self.root_shell:
            # Commandes système accessibles au shell, sans privilège root.
            action = "enable" if enabled else "disable"
            self.adb("shell", "cmd", "connectivity", "airplane-mode",
                     "disable" if enabled else "enable", check=False)
            self.adb("shell", "svc", "wifi", action)
            self.adb("shell", "svc", "data", action, check=False)
            # Certaines images TV utilisent Ethernet. On ne devine pas sa
            # commande : on agit seulement si l'aide du service l'annonce.
            if "set-ethernet-enabled" in self.ethernet_help:
                self.adb("shell", "cmd", "ethernet", "set-ethernet-enabled",
                         "true" if enabled else "false")
            connectivity = ""
            offline = False
            online = False
            for _ in range(8):
                connectivity = self.adb("shell", "dumpsys", "connectivity")
                offline = bool(re.search(
                    r"Active default network:\s*(?:none|null|-1)\b",
                    connectivity, re.IGNORECASE))
                online = bool(re.search(r"Active default network:\s*\d+\b",
                                        connectivity, re.IGNORECASE))
                if (not enabled and offline) or (enabled and online):
                    break
                time.sleep(0.5)
            (self.out / ("network-online.txt" if enabled else "network-offline.txt")).write_text(connectivity)
            if not enabled and not offline:
                raise NotExecuted("TV sans root : Wi-Fi/data coupés, mais absence de réseau par défaut non prouvée")
            if enabled and not online:
                raise RuntimeError("Réseau réactivé, mais aucune route par défaut active n'est prouvée")
            return
        for firewall in ("iptables", "ip6tables"):
            rule = ["OUTPUT", "!", "-o", "lo", "-j", "REJECT"]
            # Retirer seulement notre règle exacte, sans vider le pare-feu.
            for _ in range(4):
                proc = subprocess.run(["adb", "-s", self.serial, "shell", firewall,
                                       "-w", "-C", *rule], capture_output=True)
                if proc.returncode:
                    break
                self.adb("shell", firewall, "-w", "-D", *rule)
            if not enabled:
                self.adb("shell", firewall, "-w", "-I", "OUTPUT", "1", *rule[1:])
                self.adb("shell", firewall, "-w", "-C", *rule)

    def fixture_lock(self, value):
        # Préférences de l'AVD seulement. On n'efface pas un verrou du client.
        if not self.root_shell:
            raise NotExecuted("Image Android TV de production : données privées inaccessibles à adbd non root; injection de verrou/stockage non exécutée")
        self.adb("shell", "am", "force-stop", PACKAGE)
        directory = f"/data/user/0/{PACKAGE}/shared_prefs"
        path = directory + "/FlutterSharedPreferences.xml"
        raw = self.adb("shell", "cat", path, check=False)
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            root = ET.Element("map")
        for item in list(root):
            if item.get("name") == "flutter.security.lock_on_open":
                root.remove(item)
        if value is True:
            ET.SubElement(root, "boolean", name="flutter.security.lock_on_open", value="true")
        elif value == "corrupt":
            ET.SubElement(root, "string", name="flutter.security.lock_on_open").text = "QA_INVALID_TYPE"
        else:
            raise RuntimeError("Fixture de déverrouillage interdite")
        local = self.out / "fixture-preferences.xml"
        local.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
        uid = self.adb("shell", "stat", "-c", "%u", f"/data/user/0/{PACKAGE}").strip()
        if not uid.isdigit():
            raise RuntimeError("UID app invalide")
        self.adb("shell", "mkdir", "-p", directory)
        self.adb("push", str(local), path)
        self.adb("shell", "chown", f"{uid}:{uid}", directory, path)
        self.adb("shell", "chmod", "660", path)
        self.adb("shell", "restorecon", "-R", directory, check=False)
        local.unlink()  # Les préférences complètes ne quittent pas l'émulateur.

    def case(self, name, fn):
        started = time.monotonic()
        result = {"case": name, "profile": self.profile}
        self.case_pids = set()
        try:
            detail = fn()
            # La lecture exige ses propres preuves (HTTP et images décodées).
            # UIAutomator ne fournit pas toujours un arbre pendant la vidéo
            # native ; son XML final n'est pas une preuve de décodage.
            playback_proven = (name.startswith("07-playback-") and isinstance(detail, dict)
                               and detail.get("proof") == "HTTP 200/206 et deux captures de mire colorée en mouvement")
            self.capture(name, include_xml=not playback_proven)
            result.update(status="passed", detail=detail or "Contrôle UI satisfait")
            if playback_proven:
                result["accessibilityLimit"] = "Arbre UI non utilisé comme preuve pendant la vidéo native; contrôle HTTP, images et processus vivant conservé"
        except NotExecuted as unavailable:
            result.update(status="not_executed", reason=str(unavailable))
        except Exception as error:
            result.update(status="failed", error=str(error))
            try:
                self.capture(name + "-failure")
            except Exception as capture_error:
                result["captureError"] = str(capture_error)
        video_errors = self.collect_touch_videos()
        if video_errors:
            result["touchVideoErrors"] = video_errors
        try:
            log = self.app_log()
            (self.out / f"{name}-app-logcat.txt").write_text(log)
            fatal = re.search(
                r"(?im)^.*(?:Unhandled Exception|FATAL EXCEPTION|"
                r"Dart Error:.*Isolate|A RenderFlex overflowed).*$", log)
            if fatal:
                result.update(status="failed", dartError=fatal.group(0)[-600:])
            native = re.search(
                r"(?im)^.*(?:java\.lang\.NoSuchMethodError|"
                r"java\.lang\.RuntimeException: Missing type parameter).*$", log)
            if native:
                result.update(status="failed", nativeError=native.group(0)[-600:])
        except Exception as log_error:
            result["logCollectionError"] = str(log_error)
        if result["status"] == "passed":
            try:
                result["alivePid"] = self.require_alive()
            except RuntimeError as stopped:
                result.update(status="failed", error=str(stopped))
        if result["status"] == "failed":
            try:
                self.process_diagnostics(name)
            except Exception as diagnostic_error:
                result["processDiagnosticError"] = str(diagnostic_error)
        result["seconds"] = round(time.monotonic() - started, 2)
        self.results.append(result)
        self.report()
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return result["status"] == "passed"

    def app_log(self):
        pid = self.adb("shell", "pidof", PACKAGE, check=False).strip().split(" ")[0]
        if pid.isdigit():
            self.case_pids.add(pid)
            self.last_pid = pid
        pids = self.case_pids | ({self.last_pid} if self.last_pid else set())
        if not pids:
            return "Aucun PID démarré pour ce cas.\n"
        # Ne pas perdre les dernières traces quand le processus vient de mourir.
        log = "" if pid.isdigit() else "Processus arrêté; historique du dernier PID conservé.\n"
        for saved in sorted(pids, key=int):
            log += f"\n--- PID {saved} ---\n" + self.adb(
                "logcat", "-d", "--pid=" + saved, "-v", "threadtime", check=False)
        log = re.sub(r"(?i)(authorization|token|secret|password)([=: ]+)\S+",
                     r"\1\2[redacted]", log)
        return re.sub(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b", "[device-id]", log)

    def report(self):
        (self.out / "report.json").write_text(json.dumps({
            "environment": "Android emulator; not physical hardware",
            "profile": self.profile, "package": PACKAGE,
            "rootShell": self.root_shell,
            "cases": self.results,
            "limits": [
                "Aucun téléphone ni téléviseur physique connecté.",
                "Lecture: requête média locale et deux images colorées différentes; revue humaine des captures conservée.",
                "Hors ligne : pare-feu sur image root, sinon radios/ethernet désactivés et absence de réseau par défaut vérifiée.",
                "Les tests d'erreur de verrou touchent uniquement les données jetables de l'AVD.",
            ],
        }, ensure_ascii=False, indent=2) + "\n")

    def cold(self, online):
        self.network(online)
        self.adb("shell", "am", "force-stop", PACKAGE)
        self.adb("shell", "pm", "clear", PACKAGE)
        self.launch()
        self.ready()
        return "Installation vide: sortie du logo et commandes d'accueil visibles"

    def open_add_form(self):
        self.select(ADD)
        self.wait_labels(("M3U URL", "URL M3U"))
        return "Formulaire M3U ouvert depuis le bouton de l'accueil"

    def resume(self):
        self.launch()
        self.ready()
        self.key("KEYCODE_HOME")
        time.sleep(2)
        self.adb("shell", "am", "start", "-W", "-n", self.component)
        self.ready()
        return "Retour d'arrière-plan: commandes d'accueil visibles"

    def import_list(self):
        self.network(True)
        self.launch()
        self.ready()
        self.select(ADD)
        root = self.wait_labels(("M3U URL", "URL M3U"))
        fields = [n for n in root.iter("node")
                  if n.get("class") == "android.widget.EditText" and self.bounds(n)]
        if not fields:
            raise RuntimeError("Champ de saisie M3U non accessible")
        # Saisie d'URL au clavier, après accès au formulaire par les commandes UI.
        x, y = self.center(self.bounds(fields[0]))
        self.adb("shell", "input", "tap", str(x), str(y))
        self.adb("shell", "input", "text", PLAYLIST_URL)
        self.key("KEYCODE_BACK")
        self.select(("Load my channels", "Charger mes chaînes"))
        time.sleep(6)
        # La calibration facultative est une vraie feuille de l'app existante.
        root, _ = self.tree()
        later = ("Later", "Plus tard", "Not now", "Pas maintenant")
        if self.matching(root, later):
            self.select(later)
        self.launch()
        self.ready()
        root, _ = self.tree()
        if self.matching(root, ADD):
            raise RuntimeError("L'import n'a pas remplacé l'écran de liste vide")
        media_log = (self.out / "media-http.txt").read_text(errors="replace")
        if 'GET /emotion-authorized.m3u' not in media_log or ' 200 ' not in media_log:
            raise RuntimeError("Le serveur de test ne prouve pas le téléchargement M3U")
        return "Liste de 4 mires locales importée par le formulaire utilisateur"

    def destination(self, index):
        self.launch()
        self.ready()
        self.select(MENU[index])
        if index == 0:
            self.select(("Emotion QA Live",), reveal=True)
        # Ces éléments appartiennent aux destinations existantes, pas au menu.
        markers = (
            ("Emotion QA Direct",),
            ("Emotion QA Film",),
            ("Emotion QA Serie", "Emotion QA Serie S01E01"),
            ("Highlights", "À l’affiche", "My teams", "Mes équipes", "My matches", "Mes matchs"),
            # La liste M3U sans nom saisi affiche son URL complète.
            ("My source", "Ma source", PLAYLIST_URL),
        )
        if index <= 2:
            self.reveal_target(markers[index])
        else:
            self.wait_labels(markers[index], timeout=35)
        return "Destination ouverte depuis son raccourci; liste locale conservée"

    def playback(self, kind):
        from PIL import Image, ImageChops

        names = {"direct": (0, "direct.ts"), "film": (1, "film.mp4"),
                 "episode": (2, "episode.mp4"), "sports": (0, "sports.ts")}
        index, path = names[kind]
        if kind == "sports":
            self.launch()
            self.ready()
            self.select(MENU[0])
            self.select(("Emotion QA Sports group",), reveal=True)
            self.wait_labels(("Emotion QA Sports",))
        else:
            self.destination(index)
        requests = re.compile(r'GET /' + re.escape(path) + r' [^\n]*" (?:200|206) ')
        log_path = self.out / "media-http.txt"
        before = len(requests.findall(log_path.read_text(errors="replace")))
        if kind == "direct":
            self.select(("Emotion QA Direct",), reveal=True)
        elif kind == "sports":
            self.select(("Emotion QA Sports",), reveal=True)
        elif kind == "film":
            self.select(("Emotion QA Film",), reveal=True)
            self.select(("Watch", "Regarder", "Resume", "Reprendre"), reveal=True)
        else:
            self.select(("Emotion QA Serie",), reveal=True)
            self.select(("S01E01 · Emotion QA Serie S01E01",), reveal=True)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            count = len(requests.findall(log_path.read_text(errors="replace")))
            if count > before:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Aucune requête HTTP 200/206 du lecteur vers " + path)
        time.sleep(3)
        first = self.adb("exec-out", "screencap", "-p", binary=True)
        time.sleep(2)
        second = self.adb("exec-out", "screencap", "-p", binary=True)
        (self.out / f"playback-{kind}-1.png").write_bytes(first)
        (self.out / f"playback-{kind}-2.png").write_bytes(second)

        def middle(raw):
            image = Image.open(io.BytesIO(raw)).convert("RGB")
            w, h = image.size
            return image.crop((w//5, h//3, 4*w//5, 2*h//3)).resize((160, 90))

        frame1, frame2 = middle(first), middle(second)
        pixels = list(frame2.getdata())
        colored = sum(max(p)-min(p) > 85 and max(p) > 100 for p in pixels) / len(pixels)
        changed = sum(max(p) > 20 for p in ImageChops.difference(frame1, frame2).getdata()) / len(pixels)
        if colored < 0.12 or changed < 0.005:
            raise RuntimeError(f"Mire décodée/mobile non prouvée: couleur={colored:.4f}, changement={changed:.4f}")
        proof = {"media": path, "newHttpRequests": count-before,
                 "coloredPixelFraction": round(colored, 4),
                 "changedPixelFraction": round(changed, 4),
                 "proof": "HTTP 200/206 et deux captures de mire colorée en mouvement"}
        (self.out / f"playback-{kind}.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n")
        return proof

    def pinned_menu(self):
        self.launch()
        root = self.ready()
        before = []
        for labels in MENU:
            nodes = self.matching(root, labels)
            if not nodes:
                raise RuntimeError("Une destination du menu n'est pas visible")
            before.append(self.bounds(nodes[0]))
        if self.profile == "phone":
            self.adb("shell", "input", "swipe", "390", "1350", "390", "650", "450")
        else:
            for _ in range(7):
                self.key("KEYCODE_DPAD_DOWN")
        root, _ = self.tree()
        after = []
        for labels in MENU:
            nodes = self.matching(root, labels)
            if not nodes:
                raise RuntimeError("Le menu a disparu pendant le défilement")
            after.append(self.bounds(nodes[0]))
        if before != after:
            raise RuntimeError(f"Le menu a bougé: {before} -> {after}")
        return "Positions des cinq raccourcis inchangées après défilement"

    def locked(self):
        self.fixture_lock(True)
        self.launch()
        root = self.wait_labels(LOCKED)
        if self.matching(root, ADD + MENU[4]):
            raise RuntimeError("Accueil accessible alors que le verrou est actif")
        self.capture("lock-cold-start")
        self.key("KEYCODE_HOME")
        self.adb("shell", "am", "start", "-W", "-n", self.component)
        self.wait_labels(LOCKED)
        self.key("KEYCODE_BACK")
        self.adb("shell", "am", "start", "-W", "-n", self.component)
        self.wait_labels(LOCKED)
        return "Verrou actif conservé au démarrage, après arrière-plan et après Retour"

    def retry_failed_storage(self):
        self.fixture_lock("corrupt")
        self.launch()
        root = self.wait_labels(LOCK_ERROR)
        if self.matching(root, ADD + MENU[4]):
            raise RuntimeError("Verrou inconnu traité comme désactivé")
        self.capture("retry-storage-error")
        self.select(RETRY)
        root = self.wait_labels(LOCK_ERROR)
        if self.matching(root, ADD + MENU[4]):
            raise RuntimeError("Réessayer a ouvert l'accueil malgré le stockage invalide")
        return "Erreur de stockage visible; Réessayer relance sans ouvrir un verrou inconnu"

    def run(self):
        category = "android.intent.category.LEANBACK_LAUNCHER" if self.profile == "tv" \
            else "android.intent.category.LAUNCHER"
        self.component = self.adb("shell", "cmd", "package", "resolve-activity", "--brief",
                                  "-a", "android.intent.action.MAIN", "-c", category,
                                  PACKAGE).strip().splitlines()[-1]
        if not self.component.startswith(PACKAGE + "/"):
            raise RuntimeError("Activité de lancement absente: " + self.component)
        self.adb("logcat", "-c")
        self.case("01-cold-offline-home", lambda: self.cold(False))
        if self.results[-1]["status"] != "not_executed":
            self.case("01b-offline-add-form", self.open_add_form)
        self.case("02-cold-online-home", lambda: self.cold(True))
        self.case("02b-online-add-form", self.open_add_form)
        self.case("03-background-resume", self.resume)
        imported = self.case("04-import-authorized-list", self.import_list)
        if imported:
            for index, name in enumerate(("direct", "films", "series", "sports", "playlists")):
                self.case(f"05-{index}-{name}", lambda i=index: self.destination(i))
            self.case("06-fixed-menu", self.pinned_menu)
            self.case("07-catalogue-background-resume", self.resume)
            for kind in ("direct", "film", "episode", "sports"):
                self.case("07-playback-" + kind, lambda k=kind: self.playback(k))
        else:
            self.results.append({"case": "catalogue-navigation", "status": "blocked",
                                 "reason": "Import non prouvé; aucune validation inventée"})
        self.case("08-lock-cold-background-back", self.locked)
        self.case("09-storage-error-retry-closed", self.retry_failed_storage)
        self.network(True)
        # Journal limité au PID de l'app, puis masquage des identifiants réseau.
        (self.out / "app-logcat.txt").write_text(self.app_log())
        crashes = self.adb("logcat", "-d", "-b", "crash")
        if PACKAGE in crashes:
            self.results.append({"case": "android-crash-buffer", "status": "failed",
                                 "error": "Le tampon crash mentionne le package"})
        self.report()
        # Les capacités non disponibles restent visibles, jamais comptées comme
        # passées. Un échec réel ou un import bloqué conserve un code de sortie 1.
        return 0 if all(r["status"] in ("passed", "not_executed") for r in self.results) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--serial", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--profile", choices=("phone", "tv"), required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    raise SystemExit(Smoke(args.serial, args.out, args.profile).run())
