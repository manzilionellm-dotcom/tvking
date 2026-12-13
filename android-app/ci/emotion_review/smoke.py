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

PACKAGE = "com.manzilionellm.tvking.emotionreview3"
BASELINE_PACKAGE = "com.manzilionellm.tvking.emotionreview2"
PLAYLIST_URL = "http://127.0.0.1:18472/emotion-authorized.m3u"
ADD = ("Ajouter une liste", "Add an M3U list", "Ajouter une liste M3U")
CHANNELS = ("Chaînes", "Channels")
HOME_ENTRY = ("Accueil", "Home")
ALL_CHANNELS = ("Toutes les chaînes", "All channels")
FULLSCREEN = ("Plein écran", "Full screen", "Fullscreen")
IMPORT_READY = ("Playlist ready", "Liste prête")
# Petite commande « Actualiser » de l'Accueil (icône seule, nom lu par
# TalkBack) : elle re-télécharge les listes actives.
REFRESH = ("Refresh", "Actualiser")
IMPORT_DOWNLOADING = ("Downloading playlist…", "Téléchargement de la liste…")
PREVIEW_ERROR = ("Lecture indisponible", "Playback unavailable", "Aperçu indisponible")
# Essai 8 : le lecteur de Chaînes n'affiche plus que « Réessayer ». Changer
# de chaîne se fait dans la liste (toucher ou télécommande).
CONNECTING = ("Connexion…", "Connecting…")
SLOGAN = ("Press Play. Feel at Home.",)
LISTS_TAGLINE = ("Your TV. Your Playlists.",)
WELCOME = ("Bienvenue.", "Welcome.")
WELCOME_ADD = ("Ajouter une liste", "Add a playlist")
WELCOME_M3U = ("Coller un lien M3U", "Paste an M3U link")
WELCOME_XTREAM = ("Identifiants Xtream", "Xtream login")
IMPORT_FAILED = ("Échec de l’import", "Import failed")
EDIT_LINK = ("Modifier le lien", "Edit the link")
FLAKY_URL = PLAYLIST_URL.rsplit("/", 1)[0] + "/emotion-flaky.m3u"
DEMO_URL = PLAYLIST_URL.rsplit("/", 1)[0] + "/throttled/emotion-demo-3000.m3u"
TIMING = re.compile(
    r"^\s*(\d+\.\d+)\s+\d+\s+\d+\s+[VDIWEF]\s+flutter\s*:\s*EMOTION_TIMING\s+(\S+)(.*)$")
ALL_GROUPS = ("Tous les groupes",)
# Étiquettes d'accessibilité des trois panneaux larges (TV et téléphone en
# paysage). Elles sont lues dans UN SEUL arbre UIAutomator : même cadre.
PANEL_LABELS = (("Panneau des groupes",), ("Panneau des chaînes",),
                ("Panneau de l’aperçu", "Panneau de l'aperçu"))
PANEL_SHARES = (0.22, 0.27, 0.51)
PREVIEW_ERROR_URL = PLAYLIST_URL.rsplit("/", 1)[0] + "/emotion-preview-error.m3u"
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
    def __init__(self, serial, out, profile, package=PACKAGE, entry="channels"):
        if package not in (PACKAGE, BASELINE_PACKAGE):
            raise RuntimeError("Package de revue non autorisé")
        self.package, self.entry = package, entry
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
        self.demo_ready = False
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

    def source_fields(self, root):
        """Champs URL/nom réels ; les champs TV au repos sont des View readonly."""
        nodes = list(root.iter("node"))
        positions = {node: index for index, node in enumerate(nodes)}
        visible = [node for node in nodes if self.bounds(node)
                   and node.get("enabled") != "false"
                   and node.get("package", self.package) == self.package]
        native = [node for node in visible if node.get("class") == "android.widget.EditText"]
        if len(native) > 2:
            raise RuntimeError("Formulaire M3U ambigu : plus de deux champs éditables")
        if len(native) == 2 or self.profile != "tv":
            if not native:
                raise RuntimeError("Formulaire M3U : aucun champ EditText accessible")
            return sorted(native, key=lambda node: self.bounds(node)[1])

        # Libellés exacts loginUrlM3u/loginNameOptional, et bouton suivant.
        # L'XML réel expose URL, View vide, Nom, View vide, Charger. On exige
        # à la fois cet ordre et les limites visibles ; aucun pixel fixe.
        labels = (("M3U URL", "URL M3U"), ("Name (optional)", "Nom (optionnel)"),
                  ("Load my channels", "Charger mes chaînes"))
        anchors = []
        for aliases in labels:
            found = [node for node in self.matching(root, aliases) if node in visible]
            if len(found) != 1:
                raise RuntimeError("Formulaire M3U TV : libellé absent ou ambigu (" + aliases[0] + ")")
            anchors.append(found[0])

        result = []
        for label, following in zip(anchors, anchors[1:]):
            start, end = self.bounds(label), self.bounds(following)

            def in_field_area(node):
                bounds = self.bounds(node)
                return (positions[label] < positions[node] < positions[following]
                        and start[0] <= bounds[0] < bounds[2] <= start[2]
                        and start[3] <= bounds[1] < bounds[3] <= end[1])

            candidates = [node for node in native if in_field_area(node)]
            if not candidates:
                candidates = [node for node in visible if in_field_area(node)
                              and node.get("class") == "android.view.View"
                              and node.get("focusable") == "true"
                              and not self.node_text(node).strip()]
            if len(candidates) != 1:
                raise RuntimeError("Formulaire M3U TV : champ absent ou ambigu sous "
                                   + self.node_text(label))
            result.append(candidates[0])
        return result

    def activate_source_field(self, node, name):
        # Le tap n'est pas une preuve d'édition : sur TV il fait d'abord
        # passer le TextField de readonly à éditable. Attendre le vrai
        # EditText focalisé avant de transmettre le moindre caractère.
        x, y = self.center(self.bounds(node))
        self.adb("shell", "input", "tap", str(x), str(y))
        self.action_number += 1
        prefix = f"source-field-{self.action_number:03d}-{name}"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            root, raw = self.tree()
            self.require_alive()
            (self.out / f"{prefix}-activated.xml").write_text(raw)
            fields = [candidate for candidate in root.iter("node")
                      if candidate.get("class") == "android.widget.EditText"
                      and candidate.get("focused") == "true"
                      and candidate.get("enabled") != "false"
                      and candidate.get("package", self.package) == self.package
                      and self.bounds(candidate)]
            if len(fields) > 1:
                raise RuntimeError("Activation M3U ambiguë : plusieurs champs éditables focalisés")
            if len(fields) == 1:
                expected_hint, actual_hint = node.get("hint", ""), fields[0].get("hint", "")
                if expected_hint and actual_hint and expected_hint != actual_hint:
                    raise RuntimeError("Le champ M3U focalisé ne correspond pas au champ touché")
                return fields[0]
            time.sleep(0.3)
        raise RuntimeError("Le champ M3U n'est pas devenu un EditText focalisé après le tap : " + name)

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
            if not self.adb("shell", "pidof", self.package, check=False).strip():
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

    def screen_size(self, root=None):
        """Largeur × hauteur de l'écran tel qu'il est AFFICHÉ (pixels).

        Emotion TV se verrouille en paysage : sur l'AVD téléphone (panneau
        portrait), « wm size » répond toujours 780x1688 alors que l'écran
        affiché fait 1688 de large. On lit donc l'arbre UIAutomator.
        """
        if root is None:
            root, _ = self.tree()
        boxes = [self.bounds(node) for node in root.iter("node")]
        boxes = [b for b in boxes if b]
        if not boxes:
            raise RuntimeError("Dimensions de l'écran affiché indisponibles")
        return max(b[2] for b in boxes), max(b[3] for b in boxes)

    def reveal_target(self, labels):
        # Recherche réservée au catalogue et aux détails média. Elle ne sert
        # jamais à prouver le démarrage, le menu fixe ou la sortie du verrou.
        controls = (["DOWN"] * 10 + ["UP"] * 4) if self.profile == "tv" else (["DOWN"] * 6 + ["UP"] * 2)
        width, height = self.screen_size()
        for attempt in range(len(controls) + 1):
            self.require_alive()
            root, _ = self.tree_for_labels(labels)
            if self.catalogue_candidates(root, labels):
                return root
            packages = {n.get("package") for n in root.iter("node")}
            if self.package not in packages:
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

    def select(self, labels, reveal=False, activate=True, timed=False):
        # Pour une mesure, démarrer à l'envoi réel du geste. L'acquisition du
        # focus TV et l'attente de stabilisation ne font pas partie du geste.
        if timed and not activate:
            raise ValueError("Mesure sans activation")
        root = self.reveal_target(labels) if reveal else self.wait_labels(labels, timeout=12)
        targets = self.catalogue_candidates(root, labels) if reveal else self.matching(root, labels)
        target = targets[0]
        self.action_number += 1
        action = {"action": self.action_number, "labels": labels,
                  "target": self.node_text(target), "bounds": self.bounds(target),
                  "unixSeconds": round(time.time(), 3), "profile": self.profile}
        if self.profile == "phone":
            x, y = self.center(self.bounds(target))
            if not activate and target.get("selected") == "true":
                # Paysage (comme IBO Pro Player) : la chaîne déjà choisie a son
                # aperçu à l'écran ; un second appui ouvrirait le plein écran.
                # « Choisir sans activer » ne touche donc pas une ligne choisie.
                action.update(method="already-selected", coordinates=[x, y])
                with (self.out / "actions.jsonl").open("a") as log:
                    log.write(json.dumps(action, ensure_ascii=False) + "\n")
                return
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
            tapped = time.monotonic()
            self.adb("shell", "input", "tap", str(x), str(y))
            if timed:
                return tapped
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
                if self.package not in packages:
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
                    action.update(method="dpad-center" if activate else "dpad-focus", focusBounds=self.bounds(current),
                                  focusText=self.node_text(current), directions=attempt)
                    with (self.out / "actions.jsonl").open("a") as log:
                        log.write(json.dumps(action, ensure_ascii=False) + "\n")
                    print(json.dumps({"uiAction": action["action"],
                                      "method": "dpad-center" if activate else "dpad-focus", "labels": labels,
                                      "directions": attempt,
                                      "before": self.screen_signature(root)},
                                     ensure_ascii=False), flush=True)
                    if labels == ADD:
                        self.start_touch_video()
                    if activate:
                        if timed:
                            # Un seul OK. Une seconde tentative rendrait
                            # impossible l'attribution du début du chargement.
                            tapped = time.monotonic()
                            self.adb("shell", "input", "keyevent", "KEYCODE_DPAD_CENTER")
                            return tapped
                        self.key("KEYCODE_DPAD_CENTER")
                        if self.profile == "tv" and attempt == 0:
                            # Fenêtre encore en « mode tactile » (aucune touche
                            # reçue depuis le lancement) : Android consomme la
                            # première touche de navigation pour en sortir et
                            # ne la transmet pas. Si l'écran n'a pas bougé et
                            # que la cible garde le focus, un second OK est
                            # le premier réellement reçu par l'app.
                            time.sleep(1.2)
                            again, _ = self.tree()
                            still = [n for n in again.iter("node")
                                     if n.get("focused") == "true" and self.bounds(n)]
                            if (self.screen_signature(again) == self.screen_signature(root)
                                    and still and self.bounds(still[-1]) == self.bounds(current)):
                                print(json.dumps({"uiAction": action["action"],
                                                  "method": "dpad-center-repeat",
                                                  "reason": "sortie du mode tactile Android"},
                                                 ensure_ascii=False), flush=True)
                                self.key("KEYCODE_DPAD_CENTER")
                    if labels == ADD and activate:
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
        pid = self.adb("shell", "pidof", self.package, check=False).strip().split(" ")[0]
        if not pid.isdigit():
            raise RuntimeError("Le processus Android s'est arrêté (dernier PID " + (self.last_pid or "inconnu") + ")")
        self.last_pid = pid
        self.case_pids.add(pid)
        return pid

    def process_diagnostics(self, name):
        # Les sorties système restent celles de cet AVD éphémère et de l'app.
        # exit-info distingue notamment ANR, manque de mémoire et arrêt explicite.
        info = self.adb("shell", "dumpsys", "activity", "exit-info", self.package, check=False)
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
        known = ADD + CHANNELS + HOME_ENTRY + ALL_CHANNELS + FULLSCREEN + tuple(label for pair in MENU for label in pair) + LOCKED + RETRY + LOCK_ERROR + (
            "M3U URL", "URL M3U", "Load my channels", "Charger mes chaînes",
            "Emotion QA Direct", "Emotion QA Film", "Emotion QA Serie",
        )
        return [label for label in known if self.matching(root, (label,))]

    def launch(self):
        self.adb("shell", "am", "force-stop", self.package)
        self.adb("shell", "am", "start", "-W", "-n", self.component)
        self.require_alive()

    def ready(self):
        if self.entry == "legacy":
            return self.wait_labels(ADD + MENU[4], timeout=45)
        # Le nouveau démarrage doit réellement être Chaînes. La présence d'un
        # menu Home ne suffit plus à valider la nouvelle route initiale.
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            root, _ = self.tree(compressed=False)
            self.require_alive()
            navigation = self.matching(root, CHANNELS) and self.matching(root, HOME_ENTRY)
            if navigation and (self.matching(root, ADD) or self.group_nodes(root)):
                return root
            time.sleep(0.5)
        raise RuntimeError("Chaînes initiale absente : commandes Accueil/Chaînes et ajout ou groupe compté exigés")

    def group_nodes(self, root, name="Toutes les chaînes"):
        pattern = re.compile(r"^" + re.escape(normal(name)) + r" · ([0-9]+)$")
        result = []
        for node in root.iter("node"):
            for line in self.node_text(node).splitlines():
                match = pattern.fullmatch(normal(line.strip()))
                if match and self.bounds(node):
                    result.append((node, line.strip(), int(match.group(1))))
        return result

    def channels_list(self):
        root = self.ready()
        groups = self.group_nodes(root)
        if not groups or groups[0][2] < 1:
            raise RuntimeError("Le groupe Toutes les chaînes est absent ou vide")
        self.select((groups[0][1],))
        return self.channel_label("Emotion QA Direct")

    def home(self):
        self.ready()
        if self.entry != "legacy":
            self.select(HOME_ENTRY)
        root = self.wait_labels(MENU[4], timeout=35)
        if any(not self.matching(root, labels) for labels in MENU):
            raise RuntimeError("L'accueil cinéma n'expose pas ses cinq destinations")
        shot = self.out / f"accueil-cinema-{self.profile}.png"
        if not shot.exists():
            shot.write_bytes(self.adb("exec-out", "screencap", "-p", binary=True))
        return root

    def resolve_activity(self):
        category = "android.intent.category.LEANBACK_LAUNCHER" if self.profile == "tv" \
            else "android.intent.category.LAUNCHER"
        self.component = self.adb("shell", "cmd", "package", "resolve-activity", "--brief",
                                  "-a", "android.intent.action.MAIN", "-c", category,
                                  self.package).strip().splitlines()[-1]
        if not self.component.startswith(self.package + "/"):
            raise RuntimeError("Activité de lancement absente: " + self.component)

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
        self.adb("shell", "am", "force-stop", self.package)
        directory = f"/data/user/0/{self.package}/shared_prefs"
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
        uid = self.adb("shell", "stat", "-c", "%u", f"/data/user/0/{self.package}").strip()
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
            if (self.entry != "legacy" and name in (
                    "01-cold-offline-channels", "02-cold-online-channels",
                    "03-background-resume") and "ai.preflight.begin" in log):
                result.update(status="failed", nativeError="Préflight GPU lancé avant une demande de lecture")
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
        pid = self.adb("shell", "pidof", self.package, check=False).strip().split(" ")[0]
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
            "profile": self.profile, "package": self.package,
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
        self.adb("shell", "am", "force-stop", self.package)
        self.adb("shell", "pm", "clear", self.package)
        self.launch()
        self.ready()
        return "Installation vide: sortie du logo, route Chaînes et ajout de liste utilisables"

    def open_add_form(self):
        self.select(ADD)
        self.wait_labels(("M3U URL", "URL M3U"))
        return "Formulaire M3U ouvert depuis le bouton de Chaînes"

    def resume(self, loaded=False):
        def expected_screen():
            root = self.ready()
            if not loaded:
                return
            deadline = time.monotonic() + 45
            while True:
                groups = self.group_nodes(root)
                if (groups and groups[0][2] == 2 and not self.matching(root, ADD)
                        and self.matching(root, CHANNELS) and self.matching(root, HOME_ENTRY)):
                    return
                if time.monotonic() >= deadline:
                    raise RuntimeError("Reprise chargée : le compteur exact de 2 chaînes n'est pas revenu")
                time.sleep(0.5)
                root, _ = self.tree(compressed=False)
                self.require_alive()

        self.launch()
        expected_screen()
        before = self.require_alive()
        self.key("KEYCODE_HOME")
        time.sleep(2)
        self.adb("shell", "am", "start", "-W", "-n", self.component)
        expected_screen()
        if self.require_alive() != before:
            raise RuntimeError("Le processus a changé pendant la reprise de Chaînes")
        return ("Retour d'arrière-plan : même processus, route Chaînes et compteur exact de 2 chaînes avant/après"
                if loaded else "Retour d'arrière-plan : même processus, route Chaînes et commandes visibles")

    def import_list(self):
        self.network(True)
        self.launch()
        self.ready()
        self.select(ADD)
        root = self.wait_labels(("M3U URL", "URL M3U"))
        fields = self.source_fields(root)
        # Saisie d'URL au clavier, après accès au formulaire par les commandes UI.
        self.activate_source_field(fields[0], "import-url")
        self.adb("shell", "input", "text", PLAYLIST_URL)
        self.key("KEYCODE_BACK")
        self.select(("Load my channels", "Charger mes chaînes"))
        # Essai 8 : sans liste utilisable, le logo centré couvre au plus 2 s,
        # puis la progression non bloquante prend le relais.
        (self.out / "connexion-logo-premier-ajout.png").write_bytes(
            self.adb("exec-out", "screencap", "-p", binary=True))
        # Le serveur local retient la fin de ce seul M3U jusqu'à l'action UI.
        # Aucune temporisation n'est compilée dans l'application.
        try:
            self.wait_labels(IMPORT_DOWNLOADING, timeout=45)
            self.capture("import-background-downloading")
            self.select(HOME_ENTRY)
            root = self.wait_labels(MENU[4])
            if any(not self.matching(root, labels) for labels in MENU):
                raise RuntimeError("Les commandes de l'accueil sont bloquées pendant l'import")
            if not self.matching(root, IMPORT_DOWNLOADING):
                raise RuntimeError("Le téléchargement n'est plus en cours pendant le contrôle d'accueil")
            server_log = (self.out / "media-http.txt").read_text(errors="replace")
            if "SLOW_SOURCE_COMPLETED" in server_log:
                raise RuntimeError("La fixture a fini avant le contrôle de navigation pendant import")
            self.capture("import-background-home-usable")
        finally:
            (self.out / "slow-source-release").write_text("release\n")
        self.wait_labels(IMPORT_READY, timeout=60)
        self.capture("import-background-ready")
        self.select(("Close", "Fermer"))
        self.launch()
        self.ready()
        root, _ = self.tree()
        if self.matching(root, ADD):
            raise RuntimeError("L'import n'a pas remplacé l'écran de liste vide")
        media_log = (self.out / "media-http.txt").read_text(errors="replace")
        if 'GET /emotion-authorized.m3u' not in media_log or ' 200 ' not in media_log:
            raise RuntimeError("Le serveur de test ne prouve pas le téléchargement M3U")
        groups = self.group_nodes(root)
        if not groups or groups[0][2] != 2:
            raise RuntimeError("La liste de 4 entrées doit exposer exactement 2 chaînes directes")
        return "4 mires importées ; Accueil actionné pendant le téléchargement retenu, puis 2 chaînes directes disponibles"

    def destination(self, index):
        self.launch()
        self.ready()
        if index == 0 and self.entry != "legacy":
            self.channels_list()
            return "Chaînes ouverte au démarrage; ligne Direct de la source locale visible"
        self.home()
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

    def channel_label(self, name):
        # Numéro dépendant de l'ordre réel, nom de fixture strict. Ne jamais
        # confondre un titre d'aperçu avec la ligne accessible de la chaîne.
        pattern = re.compile(r"^chaine [0-9]+ · " + re.escape(normal(name)) + r"$")
        for _ in range(5):
            root, _ = self.tree(compressed=False)
            self.require_alive()
            for node in root.iter("node"):
                for line in self.node_text(node).splitlines():
                    if pattern.fullmatch(normal(line.strip())) and self.bounds(node):
                        return line.strip()
            time.sleep(0.5)
        raise RuntimeError("Ligne accessible de chaîne absente : " + name)

    def media_count(self, path):
        requests = re.compile(r'GET /' + re.escape(path) + r'(?:\?[^ ]*)? [^\n]*" (?:200|206) ')
        return len(requests.findall((self.out / "media-http.txt").read_text(errors="replace")))

    def http_count(self, path, status):
        requests = re.compile(r'GET /' + re.escape(path) + r'(?:\?[^ ]*)? [^\n]*" '
                              + str(status) + r' ')
        return len(requests.findall((self.out / "media-http.txt").read_text(errors="replace")))

    def quiet_http_count(self, path, status):
        # Après l'état d'erreur, laisser finir le démontage natif. Une requête
        # automatique encore en vol ne doit pas être créditée au bouton Retry.
        deadline = time.monotonic() + 10
        count = self.http_count(path, status)
        stable_since = time.monotonic()
        while time.monotonic() < deadline:
            self.require_alive()
            time.sleep(0.25)
            current = self.http_count(path, status)
            if current != count:
                count, stable_since = current, time.monotonic()
            if time.monotonic() - stable_since >= 2:
                return count
        raise RuntimeError("Requêtes média encore automatiques après erreur : attribution au clic Réessayer impossible")

    @staticmethod
    def media_sample(raw, bounds, fullscreen):
        """Mesurer la mire, jamais le titre ou la roue de chargement."""
        from PIL import Image
        image = Image.open(io.BytesIO(raw)).convert("RGB")
        w, h = image.size
        area = bounds or (w//5, h//3, 4*w//5, 2*h//3)
        if not (0 <= area[0] < area[2] <= w and 0 <= area[1] < area[3] <= h):
            raise RuntimeError("Cadre d'aperçu hors de la capture")
        frame = image.crop(area).resize((160, 90))
        colored = [max(p)-min(p) > 85 and max(p) > 100 for p in frame.getdata()]
        fraction = sum(colored) / len(colored)
        # L'aperçu de droite occupe parfois 47 % du centre de l'écran.
        # Exiger la mire de CHAQUE côté élimine ce faux plein écran.
        left = sum(on for i, on in enumerate(colored) if i % 160 < 80) / (len(colored) / 2)
        right = 2 * fraction - left
        valid = min(left, right) >= 0.40 if fullscreen else fraction >= 0.12
        return frame, colored, fraction, valid

    @staticmethod
    def media_motion(first, second):
        from PIL import ImageChops
        diff = ImageChops.difference(first[0], second[0])
        # Une transition du noir à la première mire, ou l'animation d'une
        # commande blanche, ne prouve pas à elle seule une vidéo en mouvement.
        return sum(a and b and max(p) > 20 for a, b, p in
                   zip(first[1], second[1], diff.getdata())) / len(first[1])

    def prove_media(self, path, before, prefix, bounds=None, fullscreen=True):
        started = time.monotonic()
        deadline = started + 25
        pid = self.require_alive()
        while time.monotonic() < deadline:
            count = self.media_count(path)
            if count > before:
                break
            time.sleep(0.5)
            if self.require_alive() != pid:
                raise RuntimeError("Processus remplacé avant la première requête vidéo")
        else:
            raise RuntimeError("Aucune requête HTTP 200/206 du lecteur vers " + path)

        # Deux clichés à temps fixe passaient parfois tous les deux pendant
        # le chargement. Attendre la mire, puis exiger une seconde vue animée
        # deux secondes plus tard. Le délai de collecte reste borné.
        start_http = time.monotonic()
        first = None
        samples = []
        changed = 0.0
        try:
            while time.monotonic() - start_http < 25:
                if self.require_alive() != pid:
                    raise RuntimeError("Processus remplacé pendant la preuve vidéo")
                raw = self.adb("exec-out", "screencap", "-p", binary=True)
                at = round(time.monotonic() - start_http, 3)
                frame = self.media_sample(raw, bounds, fullscreen)
                samples.append({"afterHttpObservationSeconds": at,
                                "color": round(frame[2], 4), "mire": frame[3]})
                if not frame[3]:
                    first = None
                    (self.out / f"{prefix}-loading.png").write_bytes(raw)
                    time.sleep(0.4)
                    continue
                if first is not None:
                    changed = self.media_motion(first, frame)
                    samples[-1]["motion"] = round(changed, 4)
                    (self.out / f"{prefix}-2.png").write_bytes(raw)
                    if changed >= 0.005:
                        break
                first = frame
                (self.out / f"{prefix}-1.png").write_bytes(raw)
                time.sleep(2)
            else:
                raise RuntimeError(f"Deux images de mire en mouvement non prouvées en 25 s "
                                   f"({len(samples)} prises, changement={changed:.4f})")
        finally:
            (self.out / f"{prefix}-observations.json").write_text(json.dumps(samples, indent=2) + "\n")

        proof = {"media": path, "newHttpRequests": self.media_count(path)-before,
                 "firstColoredPixelFraction": round(first[2], 4),
                 "coloredPixelFraction": round(frame[2], 4),
                 "changedPixelFraction": round(changed, 4),
                 "videoBounds": bounds, "scope": "fullscreen" if fullscreen else "preview",
                 "alivePid": self.require_alive(),
                 "proof": "HTTP 200/206 et deux captures de mire colorée en mouvement"}
        (self.out / f"{prefix}.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n")
        return proof

    def preview_fullscreen_back(self):
        before = self.media_count("direct.ts")
        # Filmé dès le lancement : Chaînes, vraie sélection, « Connexion… »,
        # « En direct », plein écran, retour à la même ligne.
        self.adb("shell", "am", "force-stop", self.package)
        handle = self.start_recording("parcours-chaines-lecture", limit=170)
        try:
            self.launch()
            self.ready()
            result = self._preview_fullscreen_back(before)
            time.sleep(1.5)
        finally:
            video = self.stop_recording(handle)
        result["video"] = video
        return result

    def other_channel_label(self, root, label):
        """Une autre ligne de chaîne visible (pour filmer une vraie sélection)."""
        pattern = re.compile(r"^chaine [0-9]+ · .+$")
        for node in root.iter("node"):
            for line in self.node_text(node).splitlines():
                line = line.strip()
                if line != label and pattern.fullmatch(normal(line)) and self.bounds(node):
                    return line
        return None

    def _preview_fullscreen_back(self, before):
        label = self.channels_list()
        root = self.wait_labels((label,))
        # Vraie sélection filmée : une autre chaîne d'abord, puis celle-ci,
        # dont l'aperçu repart de « Connexion… ». Facultatif : une seule ligne
        # visible n'empêche pas le parcours.
        other = self.other_channel_label(root, label)
        if other:
            self.select((other,), activate=False)
            time.sleep(2.5)
            root = self.wait_labels((label,))
        previous_bounds = self.bounds(self.matching(root, (label,))[0])
        self.select((label,), activate=False)
        preview_label = ("Aperçu vidéo de Emotion QA Direct",)
        root = self.wait_labels(preview_label, timeout=30)
        row = self.matching(root, (label,))[0]
        # L'aperçu peut décaler ou recentrer la liste : c'est la position
        # AVEC l'aperçu, juste avant le plein écran, qui doit être restaurée.
        previous_bounds = self.bounds(row)
        if row.get("selected") != "true":
            raise RuntimeError("Aperçu affiché sans sa ligne sélectionnée")
        if self.profile == "tv" and row.get("focused") != "true":
            raise RuntimeError("L'aperçu TV n'a pas sa ligne sélectionnée et focalisée")
        area = self.bounds(self.matching(root, preview_label)[0])
        preview = self.prove_media("direct.ts", before, "preview-direct", bounds=area, fullscreen=False)
        # « En direct » n'apparaît QUE lorsque la vidéo joue réellement.
        playing_root = self.wait_labels(("En direct",), timeout=20)
        self.capture("chaines-apercu-en-direct")
        if not self.matching(playing_root, (label,)):
            raise RuntimeError("Ligne de la chaîne absente pendant la lecture")
        pid = self.require_alive()
        fullscreen_before = self.media_count("direct.ts")
        if self.profile == "tv":
            self.key("KEYCODE_DPAD_CENTER")
        else:
            self.select(FULLSCREEN)
        fullscreen = self.prove_media("direct.ts", fullscreen_before, "fullscreen-direct")
        self.key("KEYCODE_BACK")
        # Un seul Retour : la liste, sa ligne choisie et l'aperçu sont sur le
        # même écran, en portrait comme sur TV (plus d'étapes internes).
        root = self.wait_labels((label,), timeout=35)
        if self.profile == "phone" and not self.matching(root, preview_label):
            raise RuntimeError("Retour plein écran : aperçu non restitué")
        if not self.landscape(root):
            # Le lecteur rendait « portrait seul » en sortant : Emotion doit
            # rester en paysage après une chaîne regardée en plein écran.
            raise RuntimeError("Retour plein écran : l'app est repassée en portrait")
        row = self.matching(root, (label,))[0]
        if self.require_alive() != pid:
            raise RuntimeError("Le processus a changé au retour du plein écran")
        if row.get("selected") != "true" or self.bounds(row) != previous_bounds:
            raise RuntimeError("Retour plein écran : sélection ou position de ligne modifiée")
        if self.profile == "tv" and row.get("focused") != "true":
            raise RuntimeError("Retour plein écran : focus TV non restitué à la même ligne")
        return {"preview": preview, "fullscreen": fullscreen,
                "returnedChannel": label, "unchangedBounds": previous_bounds,
                "sameProcess": pid}

    def display_state(self):
        """Surcharges wm actuelles (taille, densité) posées par run_emulator.sh."""
        size = self.adb("shell", "wm", "size", check=False)
        density = self.adb("shell", "wm", "density", check=False)
        o_size = re.search(r"Override size:\s*(\d+x\d+)", size)
        o_density = re.search(r"Override density:\s*(\d+)", density)
        return (o_size.group(1) if o_size else None,
                o_density.group(1) if o_density else None)

    def restore_display(self, state):
        size, density = state
        self.adb("shell", "wm", "size", size or "reset", check=False)
        self.adb("shell", "wm", "density", density or "reset", check=False)
        time.sleep(1.0)

    def channels_layout(self, width_dp=None):
        if width_dp and self.profile == "phone":
            state = self.display_state()
            physical = "640x1384" if width_dp == 320 else "780x1688"
            self.adb("shell", "wm", "size", physical)
            self.adb("shell", "wm", "density", "320")
            try:
                return self._channels_layout(width_dp)
            finally:
                # Les cas suivants retrouvent l'écran de référence du run.
                self.restore_display(state)
        return self._channels_layout(width_dp)

    def _channels_layout(self, width_dp=None):
        self.launch()
        root = self.ready()
        groups = self.group_nodes(root)
        if not groups:
            raise RuntimeError("Groupe de chaînes absent dans la disposition")
        group = self.bounds(groups[0][0])
        prefix = f"channels-layout-{self.profile}-{width_dp or '1080p'}"
        self.capture(prefix + "-groups")
        label = self.channels_list()
        root = self.wait_labels((label,))
        row = self.bounds(self.matching(root, (label,))[0])
        self.capture(prefix + "-list")
        self.select((label,), activate=False)
        root = self.wait_labels(("Aperçu vidéo de Emotion QA Direct",), timeout=30)
        self.capture(prefix + "-preview")
        preview = self.bounds(self.matching(root, ("Aperçu vidéo de Emotion QA Direct",))[0])
        # TV et téléphone (toujours en paysage, comme IBO Pro Player) : trois
        # colonnes dans la même lecture de l'écran.
        if not self.landscape(root):
            raise RuntimeError("L'écran affiché n'est pas en paysage")
        group = self.bounds(self.group_nodes(root)[0][0])
        row = self.bounds(self.matching(root, (label,))[0])
        if not (self.center(group)[0] < self.center(row)[0] < self.center(preview)[0]):
            raise RuntimeError("Groupes, chaînes et aperçu ne sont pas disposés en trois colonnes")
        return {"widthDp": width_dp, "groups": group, "channel": row, "preview": preview,
                "layout": "three-columns", "panels": self.panel_shares(root)}

    def panel_shares(self, root):
        """Bornes des trois panneaux dans un même arbre et parts de largeur."""
        boxes = []
        for labels in PANEL_LABELS:
            nodes = self.matching(root, labels)
            if not nodes:
                raise RuntimeError("Panneau absent du cadre : " + labels[0])
            boxes.append(self.bounds(nodes[0]))
        widths = [b[2] - b[0] for b in boxes]
        total = sum(widths)
        shares = [round(w / total, 3) for w in widths]
        for (share, expected) in zip(shares, PANEL_SHARES):
            if abs(share - expected) > 0.03:
                raise RuntimeError(f"Parts de largeur {shares} au lieu de {PANEL_SHARES}")
        if not (boxes[0][2] <= boxes[1][0] + 2 and boxes[1][2] <= boxes[2][0] + 2):
            raise RuntimeError(f"Panneaux non juxtaposés de gauche à droite : {boxes}")
        size = self.adb("shell", "wm", "size")
        sizes = re.findall(r"(\d+)x(\d+)", size)
        return {"bounds": boxes, "shares": shares, "display": sizes[-1] if sizes else None}

    def rotation(self):
        """Rotation de l'écran principal (0 portrait naturel, 1 paysage).

        Lue dans le gestionnaire de fenêtres : sur cet AVD, les viewports de
        `dumpsys input` ne sont pas rattachés à l'écran (displayId=-1) et
        restent à 0 même après une rotation réelle.
        """
        out = self.adb("shell", "dumpsys", "window", "displays", check=False)
        found = (re.search(r"\bmRotation=(\d)\b", out)
                 or re.search(r"\bmCurRotation=(\d)\b", out)
                 or re.search(r"mCurrentRotation=ROTATION_(\d+)", out))
        if not found:
            return None
        value = int(found.group(1))
        return value // 90 if value >= 90 else value

    def rotation_diagnostic(self, name):
        lines = []
        for args in (("dumpsys", "window", "displays"), ("dumpsys", "activity", "top"),
                     ("dumpsys", "input")):
            out = self.adb("shell", *args, check=False)
            lines += [f"{' '.join(args)}: {line.strip()}" for line in out.splitlines()
                      if re.search(r"(?i)rotation|orientation", line)][:40]
        for key in ("accelerometer_rotation", "user_rotation"):
            lines.append(f"settings {key}: "
                         + self.adb("shell", "settings", "get", "system", key, check=False).strip())
        (self.out / f"rotation-{name}.txt").write_text("\n".join(lines) + "\n")
        return lines

    def wait_rotation(self, value, seconds=6.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.rotation() == value:
                time.sleep(0.8)
                return True
            time.sleep(0.5)
        return False

    def set_rotation(self, value, strict=True):
        """Rotation réelle de l'AVD ; renvoie la méthode qui a fonctionné."""
        # 1) Verrou de rotation Android (réglage utilisateur standard).
        self.adb("shell", "settings", "put", "system", "accelerometer_rotation", "0", check=False)
        self.adb("shell", "wm", "user-rotation", "lock", str(value), check=False)
        self.adb("shell", "settings", "put", "system", "user_rotation", str(value), check=False)
        if self.wait_rotation(value):
            return "verrou de rotation Android"
        # 2) Rotation physique de l'émulateur, rotation automatique activée.
        self.adb("shell", "settings", "put", "system", "accelerometer_rotation", "1", check=False)
        for _ in range(4):
            self.adb("emu", "rotate", check=False)
            self.emu_turns = (getattr(self, "emu_turns", 0) + 1) % 4
            if self.wait_rotation(value, 4.0):
                return "rotation de l'émulateur"
        if strict:
            raise RuntimeError(f"Rotation {value} non appliquée (lue : {self.rotation()})")
        return None

    def reset_rotation(self):
        # Remet le capteur virtuel et le verrou dans leur état initial.
        for _ in range((4 - getattr(self, "emu_turns", 0)) % 4):
            self.adb("emu", "rotate", check=False)
        self.emu_turns = 0
        self.adb("shell", "settings", "put", "system", "accelerometer_rotation", "0", check=False)
        self.adb("shell", "wm", "user-rotation", "lock", "0", check=False)
        self.adb("shell", "settings", "put", "system", "user_rotation", "0", check=False)
        self.wait_rotation(0, 6.0)

    def landscape(self, root):
        nodes = [self.bounds(node) for node in root.iter("node")]
        nodes = [b for b in nodes if b]
        if not nodes:
            return False
        width = max(b[2] for b in nodes) - min(b[0] for b in nodes)
        height = max(b[3] for b in nodes) - min(b[1] for b in nodes)
        return width > height

    def wait_landscape(self, timeout=15):
        """Chaînes redessiné en paysage dans l'arbre UIAutomator, ou None."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                root, _ = self.tree(compressed=False)
            except Exception:
                root = None
            if root is not None and self.landscape(root) and self.matching(root, CHANNELS):
                return root
            time.sleep(1.0)
        return None

    def phone_landscape_locked(self):
        """Comme IBO Pro Player : paysage même si l'utilisateur a verrouillé
        la rotation en PORTRAIT, sans dock du bas, trois panneaux."""
        if self.profile != "phone":
            raise NotExecuted("Cas réservé au téléphone")
        try:
            self.adb("shell", "settings", "put", "system", "accelerometer_rotation", "0", check=False)
            self.adb("shell", "wm", "user-rotation", "lock", "0", check=False)
            self.adb("shell", "settings", "put", "system", "user_rotation", "0", check=False)
            self.launch()
            root = self.ready()
            if not self.landscape(root):
                raise RuntimeError("Rotation verrouillée en portrait : l'app ne s'affiche pas en paysage")
            label = self.channels_list()
            root = self.wait_labels((label,))
            rows = self.matching(root, (label,))
            if not rows or rows[0].get("selected") != "true":
                self.select((label,), activate=True)
            preview_label = ("Aperçu vidéo de Emotion QA Direct",)
            root = self.wait_labels(preview_label, timeout=30)
            panels = self.panel_shares(root)
            if self.matching(root, ("Home", "Favorites", "Favoris", "Sport", "Add", "Ajouter")):
                raise RuntimeError("Paysage : le dock du bas reste affiché")
            width, height = self.screen_size(root)
            self.capture("channels-phone-landscape")
            return {"layout": "phone-landscape-locked", "panels": panels,
                    "displayedPx": [width, height], "userRotation": 0,
                    "rotationRead": self.rotation()}
        finally:
            self.reset_rotation()

    def channels_phone_landscape(self):
        """Téléphone en paysage : les trois panneaux dans un même cadre."""
        if self.profile != "phone":
            raise NotExecuted("Cas réservé au téléphone")
        state = self.display_state()
        before = self.rotation_diagnostic("before")
        try:
            # Comme un utilisateur : Chaînes est déjà ouvert (cas précédent) et
            # le téléphone tourne, sans relancer l'app (pas de lanceur portrait
            # intercalé pendant un redémarrage).
            self.require_alive()
            root = None
            method = self.set_rotation(1, strict=False)
            if method:
                root = self.wait_landscape()
            if root is None:
                # L'AVD n'a pas tourné l'app : même géométrie qu'un téléphone
                # tourné (844 × 390 dp) par un écran au format paysage, déclaré
                # tel quel. Une app verrouillée en portrait y resterait portrait.
                self.rotation_diagnostic("refused")
                self.reset_rotation()
                width, height = (state[0] or "780x1688").split("x")
                self.adb("shell", "wm", "size",
                         f"{max(int(width), int(height))}x{min(int(width), int(height))}")
                self.adb("shell", "wm", "density", state[1] or "320")
                time.sleep(1.0)
                method = "écran au format paysage (rotation de l'AVD sans effet sur l'app)"
                self.launch()
                root = self.ready()
            if not self.landscape(root):
                raise RuntimeError("Paysage : l'arbre UIAutomator reste en portrait "
                                   f"(méthode : {method})")
            label = self.channels_list()
            root = self.wait_labels((label,))
            rows = self.matching(root, (label,))
            # Au toucher, un appui sur la ligne DÉJÀ choisie ouvre le plein
            # écran (comportement voulu). En paysage, l'aperçu de la chaîne
            # mémorisée est déjà visible : ne choisir que si elle ne l'est pas.
            if not rows or rows[0].get("selected") != "true":
                self.select((label,), activate=True)
            preview_label = ("Aperçu vidéo de Emotion QA Direct",)
            root = self.wait_labels(preview_label, timeout=30)
            # Une seule lecture UIAutomator = un seul état affiché : les trois
            # panneaux, la ligne choisie et la vidéo y sont simultanément.
            panels = self.panel_shares(root)
            rows = self.matching(root, (label,))
            groups = self.group_nodes(root)
            if not rows or not groups:
                raise RuntimeError("Paysage : ligne ou groupe absent du même cadre")
            preview = self.bounds(self.matching(root, preview_label)[0])
            group, row = self.bounds(groups[0][0]), self.bounds(rows[0])
            if not (self.center(group)[0] < self.center(row)[0] < self.center(preview)[0]):
                raise RuntimeError("Paysage : ordre groupes → chaînes → aperçu non respecté")
            width, height = map(int, (panels["display"] or ("0", "0")))
            self.capture("channels-phone-landscape")
            if self.matching(root, ("Home", "Favorites", "Favoris", "Sport", "Add", "Ajouter")):
                raise RuntimeError("Paysage : le dock du bas reste affiché")
            return {"layout": "phone-landscape-three-panels", "panels": panels,
                    "group": group, "channel": row, "preview": preview,
                    "displayPx": [width, height], "landscapeMethod": method,
                    "rotationBefore": [line for line in before if "settings" in line]}
        finally:
            self.reset_rotation()
            self.restore_display(state)

    def launch_video(self, name, animated=True, clear=False):
        """Lancement filmé : ouverture animée (ou logo fixe) puis Chaînes."""
        # Flutter lit « transition_animation_scale » : 0 = mouvement réduit.
        scale = "1" if animated else "0"
        self.adb("shell", "settings", "put", "global", "transition_animation_scale", scale)
        remote = f"/sdcard/emotion-{name}.mp4"
        try:
            self.adb("shell", "am", "force-stop", self.package)
            if clear:
                self.adb("shell", "pm", "clear", self.package)
            self.adb("shell", "rm", "-f", remote)
            recorder = subprocess.Popen(
                ["adb", "-s", self.serial, "shell", "screenrecord", "--time-limit", "7",
                 "--bit-rate", "4000000", remote],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            time.sleep(1.0)
            started = time.monotonic()
            self.adb("shell", "am", "start", "-W", "-n", self.component)
            output, _ = recorder.communicate(timeout=25)
            (self.out / f"{name}-screenrecord.txt").write_bytes(output)
            self.adb("pull", remote, str(self.out / f"{name}.mp4"), timeout=60)
            self.adb("shell", "rm", "-f", remote, check=False)
            self.require_alive()
            root = self.ready()
            usable = round(time.monotonic() - started, 2)
            if self.matching(root, ("Skip intro", "Passer l’introduction", "Passer l'introduction")):
                raise RuntimeError("Le voile d'ouverture est encore présent après le lancement")
            return {"video": f"{name}.mp4", "animated": animated, "clearedData": clear,
                    "chainesAfterSeconds": usable,
                    "note": "Durée incluant ADB et UIAutomator ; la vidéo est la preuve visuelle."}
        finally:
            self.adb("shell", "settings", "put", "global", "transition_animation_scale", "0", check=False)

    # ------------------------------------------------------------------
    # Essai 8 : vraies vidéos, mesures côté appareil, fond figé ou non.
    # ------------------------------------------------------------------
    def start_recording(self, name, limit=170):
        remote = f"/sdcard/emotion-{name}.mp4"
        self.adb("shell", "rm", "-f", remote, check=False)
        proc = subprocess.Popen(
            ["adb", "-s", self.serial, "shell", "screenrecord",
             *(["--size", "1280x592"] if name=="Emotion-TV-phone" else []),
             "--time-limit", str(limit),
             "--bit-rate", "3000000", remote],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        # Laisser l'encodeur démarrer avant la première action filmée.
        time.sleep(1.0)
        return name, remote, proc

    def stop_recording(self, handle):
        name, remote, proc = handle
        # SIGINT : screenrecord ferme proprement le MP4 (index écrit).
        self.adb("shell", "pkill", "-INT", "screenrecord", check=False)
        try:
            output, _ = proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            output = b""
        (self.out / f"{name}-screenrecord.txt").write_bytes(output or b"")
        time.sleep(0.5)
        self.adb("pull", remote, str(self.out / f"{name}.mp4"), timeout=90)
        self.adb("shell", "rm", "-f", remote, check=False)
        return f"{name}.mp4"

    def device_info(self):
        info = {key: self.adb("shell", "getprop", key, check=False).strip() for key in (
            "ro.product.model", "ro.build.version.release", "ro.build.version.sdk",
            "ro.product.cpu.abi", "ro.boot.qemu.avd_name")}
        meminfo = self.adb("shell", "cat", "/proc/meminfo", check=False)
        total = re.search(r"MemTotal:\s+(\d+) kB", meminfo)
        info["memTotalMb"] = int(total.group(1)) // 1024 if total else None
        info["display"] = self.adb("shell", "wm", "size", check=False).strip().replace("\n", " ; ")
        info["density"] = self.adb("shell", "wm", "density", check=False).strip().replace("\n", " ; ")
        info["kind"] = "émulateur Android (AVD), pas un appareil physique"
        return info

    def timed_launch(self, minimum=1):
        """Lancement à froid mesuré SUR L'APPAREIL : première image Flutter,
        puis première ligne utilisable et liste complète. Les durées
        ADB/UIAutomator ne sont pas comptées."""
        self.adb("shell", "am", "force-stop", self.package)
        self.adb("logcat", "-c", check=False)
        raw = self.adb("shell", "echo", "$EPOCHREALTIME", check=False).strip()
        started = float(raw) if re.fullmatch(r"\d+\.\d+", raw) else None
        self.adb("shell", "am", "start", "-W", "-n", self.component)
        root = self.ready()
        # Le premier écran peut ne contenir qu'une page. Attendre la liste
        # complète avant de relever les marqueurs, sans confondre l'instant
        # de ce contrôle avec celui de la première chaîne utilisable.
        groups = self.group_nodes(root)
        first_count = groups[0][2] if groups else 0
        deadline = time.monotonic() + 30
        while (not groups or groups[0][2] < minimum) and time.monotonic() < deadline:
            time.sleep(.3)
            self.require_alive()
            root, _ = self.tree(compressed=False)
            groups = self.group_nodes(root)
        if started is None:
            # Repli : horodatage système du lancement de l'activité.
            system = self.adb("logcat", "-d", "-v", "epoch", "-s", "ActivityTaskManager:I", check=False)
            for line in system.splitlines():
                if "START u0" in line and self.package in line:
                    started = float(line.split()[0])
        log = self.adb("logcat", "-d", "--pid=" + self.require_alive(), "-v", "epoch",
                       "-s", "flutter:I", check=False)
        marks = {}
        for line in log.splitlines():
            match = TIMING.match(line)
            if match and match.group(2) not in marks:
                marks[match.group(2)] = (float(match.group(1)), match.group(3).strip())

        def ms(key):
            if started is None or key not in marks:
                return None
            return round((marks[key][0] - started) * 1000)

        loaded, closed = ms("local_list_loaded"), ms("overlay_closed")
        # Essai 8 : repli historique sur les deux signaux indispensables.
        # Une fermeture du logo sans liste ne suffit jamais à elle seule.
        legacy = max(loaded, closed) if None not in (loaded, closed) else None
        usable = ms("channels_usable")
        return root, {
            "firstFrameMs": ms("first_frame"),
            "firstObservedChannels": first_count,
            "localPageReadyMs": ms("local_page_ready"),
            "localListLoadedMs": loaded,
            "logoClosedMs": closed,
            "legacyChannelsEstimateMs": legacy,
            "channelsUsableMarkerMs": usable,
            "channelsUsableMs": usable if usable is not None else legacy,
            "channelsUsableSource": ("channels_usable" if usable is not None else
                                     "legacy_estimate" if legacy is not None else None),
            "markers": {key: value[1] for key, value in marks.items()},
            "measuredOn": "horloge de l'appareil (logcat), depuis la demande de lancement",
        }

    @staticmethod
    def night_fraction(png):
        """Part de l'écran au bleu nuit plein de l'ouverture (#0E1840)."""
        from PIL import Image
        picture = Image.open(io.BytesIO(png)).convert("RGB")
        picture.thumbnail((320, 320))
        pixels = list(picture.getdata())
        near = sum(1 for r, g, b in pixels
                   if abs(r - 14) <= 10 and abs(g - 24) <= 10 and abs(b - 64) <= 12)
        return round(near / max(1, len(pixels)), 3)

    def background_strip(self):
        """Bande de fond à gauche, au-dessus d'un éventuel clavier."""
        from PIL import Image
        picture = Image.open(io.BytesIO(self.adb("exec-out", "screencap", "-p", binary=True))).convert("RGB")
        width, height = picture.size
        return picture.crop((int(width * .01), int(height * .12), int(width * .07), int(height * .40)))

    @staticmethod
    def strip_difference(first, second):
        from PIL import ImageChops, ImageStat
        return sum(ImageStat.Stat(ImageChops.difference(first, second)).mean) / 3

    def background_motion(self, seconds=4.0):
        first = self.background_strip()
        time.sleep(seconds)
        return round(self.strip_difference(first, self.background_strip()), 3)

    def open_my_lists(self):
        self.launch()
        self.ready()
        self.home()
        self.select(MENU[4])

    def lists_welcome(self):
        """Mes listes sans liste : bienvenue, sous-titre, trois actions, fond
        animé presque imperceptible, puis figé pendant la saisie."""
        self.network(True)
        self.adb("shell", "settings", "put", "global", "transition_animation_scale", "1")
        try:
            self.adb("shell", "am", "force-stop", self.package)
            self.adb("shell", "pm", "clear", self.package)
            self.open_my_lists()
            root = self.wait_labels(WELCOME, timeout=35)
            for labels in (LISTS_TAGLINE, WELCOME_ADD, WELCOME_M3U, WELCOME_XTREAM):
                if not self.matching(root, labels):
                    raise RuntimeError("Mes listes vide : élément absent " + "/".join(labels))
            focus = None
            if self.profile == "tv":
                # Le « + » de la barre porte le même libellé (infobulle) : la
                # vraie action d'accueil est le grand bouton, le plus large.
                add = max(self.matching(root, WELCOME_ADD),
                          key=lambda n: self.bounds(n)[2] - self.bounds(n)[0])
                focus = add.get("focused")
                if focus != "true":
                    raise RuntimeError("TV : la télécommande n'arrive pas sur « Ajouter une liste »")
            self.capture("mes-listes-vide")
            moving = self.background_motion()
            if moving <= 0.02:
                raise RuntimeError("Fond de Mes listes immobile alors que les animations sont actives")
            self.select(WELCOME_M3U)
            root = self.wait_labels(("M3U URL", "URL M3U"))
            if not self.matching(root, LISTS_TAGLINE):
                raise RuntimeError("Ajouter une liste : sous-titre « Your TV. Your Playlists. » absent")
            self.capture("ajouter-une-liste")
            fields = self.source_fields(root)
            self.activate_source_field(fields[0], "decor-typing")
            # Lien fictif, jamais chargé : seule la saisie compte ici.
            self.adb("shell", "input", "text", "http://liste.invalid/fictive.m3u")
            typing = self.background_motion()
            self.capture("ajouter-une-liste-saisie")
            if typing > 0.02:
                raise RuntimeError("Le fond bouge pendant la saisie")
            self.key("KEYCODE_BACK")
            return {"backgroundMeanDiffIdle4s": moving, "backgroundMeanDiffTyping4s": typing,
                    "tvAddFocused": focus, "captures": ["mes-listes-vide.png", "ajouter-une-liste.png",
                                                         "ajouter-une-liste-saisie.png"]}
        finally:
            self.adb("shell", "settings", "put", "global", "transition_animation_scale", "0", check=False)

    def lists_reduced_motion(self):
        """Animations réduites (réglage Android) : fond de Mes listes figé."""
        self.adb("shell", "settings", "put", "global", "transition_animation_scale", "0")
        self.open_my_lists()
        self.wait_labels(WELCOME, timeout=35)
        still = self.background_motion()
        self.capture("mes-listes-animations-reduites")
        if still > 0.02:
            raise RuntimeError("Fond en mouvement malgré « Réduire les animations »")
        return {"backgroundMeanDiff4s": still}

    @staticmethod
    def connection_logo(png):
        """Le fond uni n'est pas le logo. Chercher aussi la télévision
        orange et le sourire turquoise au centre de l'image."""
        from PIL import Image
        image = Image.open(io.BytesIO(png)).convert("RGB")
        image.thumbnail((320, 320))
        w, h = image.size
        pixels = list(image.crop((w//3, h//3, 2*w//3, 2*h//3)).getdata())
        orange = sum(r > 170 and 45 <= g <= 185 and b < 100 and r-g > 40
                     for r, g, b in pixels)
        cyan = sum(r < 125 and g > 130 and b > 110 for r, g, b in pixels)
        return orange > len(pixels) * .01 and cyan > len(pixels) * .005

    def observe_connection(self, tapped, details):
        # Les bornes de chaque capture incluent ADB et la compression PNG.
        # L'arrivée du PNG est une borne haute, pas l'instant précis de rendu.
        samples = details["logoObservations"] = []
        first, best_fraction = None, -1.0
        while time.monotonic() - tapped < 4:
            start = time.monotonic() - tapped
            shot = self.adb("exec-out", "screencap", "-p", binary=True)
            end = time.monotonic() - tapped
            night = self.night_fraction(shot)
            visible = night >= .35 and self.connection_logo(shot)
            samples.append({"fromSeconds": round(start, 3), "toSeconds": round(end, 3),
                            "night": night, "logo": visible})
            if visible:
                if first is None:
                    first = end
                if night > best_fraction:
                    best_fraction = night
                    (self.out / "connexion-logo.png").write_bytes(shot)
            elif first is not None:
                details["firstAbsentAfterLogoSeconds"] = round(end, 3)
                break
            time.sleep(.08)
        details["logoCaptureAfterSeconds"] = round(first, 3) if first is not None else None
        details["logoProvenWithin1800ms"] = first is not None and first <= 1.8

    @staticmethod
    def connection_errors(details):
        errors = []
        if not details["logoProvenWithin1800ms"]:
            errors.append("Logo non prouvé dans les 1,8 s après la commande")
        # Mesure interne indépendante de la cadence des captures et de la
        # fermeture du formulaire, qui peut temporairement masquer le logo.
        closed = details["overlayClosedMs"]
        if closed is None or closed > 2000:
            errors.append(f"Retrait du voile en 2 s non prouvé (marqueur {closed} ms)")
        for name in ("connexion-progression", "connexion-progression-2"):
            if details[f"{name}NightFraction"] > .35:
                errors.append(f"Voile encore présent sur {name}")
        return errors

    def first_slow_add_video(self):
        """Nouvelle liste LENTE (3 000 chaînes servies à ~60 Ko/s) : logo
        centré au plus 2 s, progression réelle, puis Chaînes dès que la liste
        est enregistrée. Filmé sur l'émulateur."""
        self.network(True)
        self.adb("shell", "settings", "put", "global", "transition_animation_scale", "1")
        try:
            self.adb("shell", "am", "force-stop", self.package)
            self.adb("shell", "pm", "clear", self.package)
            self.launch()
            self.ready()
            handle = self.start_recording("parcours-nouvelle-liste-lente", limit=150)
            details = {}
            try:
                self.select(ADD)
                root = self.wait_labels(("M3U URL", "URL M3U"))
                fields = self.source_fields(root)
                self.activate_source_field(fields[0], "demo-url")
                self.adb("shell", "input", "text", DEMO_URL)
                self.key("KEYCODE_BACK")
                tapped = self.select(("Load my channels", "Charger mes chaînes"), timed=True)
                self.observe_connection(tapped, details)
                # Même en cas de retard ou de preuve manquante, filmer aussi
                # la progression et la liste finale avant de rendre le verdict.
                for name, at in (("connexion-progression", 4.0), ("connexion-progression-2", 11.0)):
                    time.sleep(max(0.0, at - (time.monotonic() - tapped)))
                    shot = self.adb("exec-out", "screencap", "-p", binary=True)
                    (self.out / f"{name}.png").write_bytes(shot)
                    details[f"{name}AfterSeconds"] = round(time.monotonic() - tapped, 2)
                    details[f"{name}NightFraction"] = self.night_fraction(shot)
                pid = self.require_alive()
                log = self.adb("logcat", "-d", "--pid=" + pid, "-s", "flutter:I", check=False)
                closes = re.findall(r"EMOTION_TIMING overlay_closed mode=connect ms=(\d+)", log)
                details["overlayClosedMs"] = int(closes[-1]) if closes else None
                steps = IMPORT_DOWNLOADING + ("Analyzing channels…", "Analyse des chaînes…",
                                              "Saving playlist…", "Enregistrement de la liste…")
                try:
                    root = self.wait_labels(steps, timeout=20)
                    details["progressSeenByUiAutomator"] = True
                    texts = " ".join(self.node_text(n) for n in root.iter("node"))
                    counted = re.search(r"([0-9][0-9   ,.]*) (?:chaînes|channels)", texts)
                    details["progressText"] = counted.group(0) if counted else None
                except RuntimeError:
                    self.require_alive()
                    details["progressSeenByUiAutomator"] = False
                deadline = time.monotonic() + 120
                while True:
                    root, _ = self.tree(compressed=False)
                    self.require_alive()
                    groups = self.group_nodes(root)
                    if groups and groups[0][2] >= 3000:
                        break
                    if time.monotonic() > deadline:
                        raise RuntimeError("La nouvelle liste n'est pas apparue dans Chaînes")
                    time.sleep(1)
                details["channelsUsableAfterSeconds"] = round(time.monotonic() - tapped, 2)
                details["channelsCount"] = groups[0][2]
                self.demo_ready = True
                if details["channelsUsableAfterSeconds"] < 15:
                    raise RuntimeError("Import trop rapide pour prouver une connexion lente")
                time.sleep(2)
            finally:
                details["video"] = self.stop_recording(handle)
                (self.out / "connexion-observations.json").write_text(
                    json.dumps(details, ensure_ascii=False, indent=2) + "\n")
            self.capture("connexion-chaines")
            if "THROTTLED_SOURCE_COMPLETED" not in (self.out / "media-http.txt").read_text(errors="replace"):
                raise RuntimeError("Le serveur local ne prouve pas la connexion lente")
            errors = self.connection_errors(details)
            if errors:
                raise RuntimeError(" / ".join(errors))
            details["note"] = "Durées vues depuis l'hôte (ADB/UIAutomator inclus) ; la vidéo est la preuve visuelle."
            return details
        finally:
            self.adb("shell", "settings", "put", "global", "transition_animation_scale", "0", check=False)

    def saved_list_start(self, online, video=None, minimum=1):
        """Démarrage avec liste enregistrée : données locales tout de suite,
        en ligne comme hors ligne. Mesures prises sur l'appareil."""
        handle = None
        try:
            self.network(online)
            self.adb("shell", "settings", "put", "global", "transition_animation_scale", "1")
            if video:
                self.adb("shell", "am", "force-stop", self.package)
                handle = self.start_recording(video, limit=40)
            root, timing = self.timed_launch(minimum)
            groups = self.group_nodes(root)
            if not groups or groups[0][2] < minimum:
                raise RuntimeError("La liste enregistrée n'est pas affichée entièrement")
            if self.matching(root, SLOGAN):
                raise RuntimeError("Le logo couvre encore Chaînes alors que la liste est prête")
            timing.update(online=online, channels=groups[0][2], device=self.device_info())
            if handle:
                time.sleep(1.5)
                timing["video"] = self.stop_recording(handle)
                handle = None
            return timing
        finally:
            if handle:
                self.stop_recording(handle)
            self.adb("shell", "settings", "put", "global", "transition_animation_scale", "0", check=False)
            if not online:
                self.network(True)

    def import_failure_retry(self):
        """Échec réel (HTTP 503) puis reprise : la dernière liste valide reste
        affichée, le lien saisi est conservé, « Réessayer » relance."""
        self.network(True)
        release = self.out / "flaky-source-release"
        release.unlink(missing_ok=True)
        self.launch()
        root = self.ready()
        before = self.group_nodes(root)
        if not before:
            raise RuntimeError("Aucune liste valide avant l'échec")
        self.home()
        self.select(MENU[4])
        self.select(("Add a playlist", "Ajouter une liste", "Ajouter une playlist"))
        root = self.wait_labels(("M3U URL", "URL M3U"))
        fields = self.source_fields(root)
        self.activate_source_field(fields[0], "flaky-url")
        self.adb("shell", "input", "text", FLAKY_URL)
        self.key("KEYCODE_BACK")
        self.select(("Load my channels", "Charger mes chaînes"))
        root = self.wait_labels(IMPORT_FAILED, timeout=60)
        if not self.matching(root, RETRY) or not self.matching(root, EDIT_LINK):
            raise RuntimeError("Échec visible sans « Réessayer » et « Modifier le lien »")
        kept = self.group_nodes(root)
        if not kept or kept[0][2] != before[0][2]:
            raise RuntimeError("La dernière liste valide n'est plus affichée après l'échec")
        self.capture("import-echec")
        self.select(EDIT_LINK)
        root = self.wait_labels(("M3U URL", "URL M3U"))
        if not any("emotion-flaky.m3u" in (n.get("text") or "") for n in root.iter("node")):
            raise RuntimeError("Le lien saisi n'est pas conservé après l'échec")
        self.capture("import-echec-lien-conserve")
        self.select(("Load my channels", "Charger mes chaînes"))
        self.wait_labels(IMPORT_FAILED, timeout=60)
        failures = self.http_count("emotion-flaky.m3u", 503)
        if failures < 2:
            raise RuntimeError("Le second essai n'a pas réellement contacté la source")
        release.write_text("release\n")
        self.select(RETRY)
        self.wait_labels(IMPORT_READY, timeout=60)
        self.capture("import-reprise")
        self.select(("Close", "Fermer"))
        root = self.ready()
        groups = self.group_nodes(root, "Emotion QA Reprise")
        if not groups or groups[0][2] != 2:
            raise RuntimeError("La liste reprise n'expose pas ses deux chaînes")
        return {"http503": failures, "previousListKept": before[0][2],
                "linkKeptInForm": True, "retryOk": True}

    def playback(self, kind):
        names = {"direct": (0, "direct.ts"), "film": (1, "film.mp4"),
                 "episode": (2, "episode.mp4"), "sports": (0, "sports.ts")}
        index, path = names[kind]
        before = self.media_count(path)
        if kind in ("direct", "sports") and self.entry != "legacy":
            self.launch()
            self.channels_list()
            name = "Emotion QA Direct" if kind == "direct" else "Emotion QA Sports"
            label = self.channel_label(name)
            self.select((label,), activate=False)
            if self.profile == "tv":
                self.key("KEYCODE_DPAD_CENTER")
            else:
                self.select(FULLSCREEN)
        else:
            self.destination(index)
        if kind == "film":
            self.select(("Emotion QA Film",), reveal=True)
            self.select(("Watch", "Regarder", "Resume", "Reprendre"), reveal=True)
        elif kind == "episode":
            self.select(("Emotion QA Serie",), reveal=True)
            self.select(("S01E01 · Emotion QA Serie S01E01",), reveal=True)
        return self.prove_media(path, before, "playback-" + kind)

    def home_refresh(self):
        # « Actualiser » de l'Accueil, comme sur la capture de référence : la
        # liste active est RÉELLEMENT re-téléchargée (nouvelle réponse 200 du
        # serveur local), le bandeau partagé annonce « Liste prête », puis
        # après relance les 2 chaînes directes sont toujours là, complètes.
        self.launch()
        root = self.home()
        if not self.matching(root, REFRESH):
            raise RuntimeError("Actualiser absent de l'accueil")
        before = self.http_count("emotion-authorized.m3u", 200)
        self.select(REFRESH)
        self.wait_labels(IMPORT_READY, timeout=60)
        after = self.http_count("emotion-authorized.m3u", 200)
        if after <= before:
            raise RuntimeError("Actualiser n'a pas re-téléchargé la liste active")
        self.capture("accueil-actualiser-pret")
        self.launch()
        root = self.ready()
        groups = self.group_nodes(root)
        if not groups or groups[0][2] != 2:
            raise RuntimeError("Après Actualiser, la liste doit garder ses 2 chaînes directes")
        return {"playlistRequests200": [before, after], "liveChannelsAfter": groups[0][2],
                "proof": "Nouvelle réponse HTTP 200 de la source, bandeau « Liste prête », liste complète après relance"}

    def pinned_menu(self):
        self.launch()
        root = self.home()
        before = []
        for labels in MENU:
            nodes = self.matching(root, labels)
            if not nodes:
                raise RuntimeError("Une destination du menu n'est pas visible")
            before.append(self.bounds(nodes[0]))
        if self.profile == "phone":
            width, height = self.screen_size(root)
            self.adb("shell", "input", "swipe", str(width // 2), str(int(height * .8)),
                     str(width // 2), str(int(height * .4)), "450")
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

    def resume_from_video(self):
        # Le retour depuis un lecteur détruit aussi une surface native : ce
        # cas couvre le risque ANR observé, sans force-stop ni nouvelle donnée.
        before = self.require_alive()
        self.key("KEYCODE_HOME")
        time.sleep(2)
        self.adb("shell", "am", "start", "-W", "-n", self.component)
        if self.require_alive() != before:
            raise RuntimeError("Le processus a changé pendant la reprise depuis le lecteur")
        # Le film est ouvert depuis l'accueil cinéma : le retour normal peut
        # retrouver cet accueil après le lecteur et ses pages de catalogue.
        # Il faut alors ACTIONNER Direct et retrouver la liste, pas accepter
        # une image d'accueil seule ni relancer le processus pour obtenir Vert.
        for step in range(1, 5):
            self.key("KEYCODE_BACK")
            root, raw = self.tree(compressed=False)
            (self.out / f"film-resume-back-{step}.xml").write_text(raw)
            if self.require_alive() != before:
                raise RuntimeError("Le processus a changé en quittant le lecteur repris")
            route = "Retour vers Chaînes"
            if all(self.matching(root, labels) for labels in MENU):
                self.capture("film-resume-origin-home", include_xml=False)
                self.select(MENU[0])
                root = self.ready()
                route = "Retour vers l'accueil d'origine, puis Direct actionné"
            groups = self.group_nodes(root)
            if groups and self.matching(root, CHANNELS):
                if groups[0][2] != 2:
                    raise RuntimeError("La liste après reprise du film ne contient plus exactement 2 chaînes")
                if self.require_alive() != before:
                    raise RuntimeError("Le processus a changé en rouvrant Chaînes après le film")
                return {"sameProcess": before, "backPresses": step,
                        "route": route, "sourceLiveCount": 2,
                        "proof": "Retour UI et liste conservée, sans relancement de l'application"}
        raise RuntimeError("Chaînes non retrouvé après reprise et fermeture du lecteur")

    def preview_error_retry(self):
        bad_path = "preview-unavailable.ts"
        self.network(True)
        self.launch()
        root = self.ready()
        via_lists = not bool(self.matching(root, ADD))
        if via_lists:
            self.home()
            self.select(MENU[4])
            self.select(("Add a playlist", "Ajouter une playlist"))
        else:
            self.select(ADD)
        root = self.wait_labels(("M3U URL", "URL M3U"))
        fields = self.source_fields(root)
        self.activate_source_field(fields[0], "preview-error-url")
        self.adb("shell", "input", "text", PREVIEW_ERROR_URL)
        self.key("KEYCODE_BACK")
        root = self.wait_labels(("Load my channels", "Charger mes chaînes"))
        fields = self.source_fields(root)
        if len(fields) != 2:
            raise RuntimeError("Les deux champs M3U URL/nom ne sont pas identifiables pour la fixture")
        self.activate_source_field(fields[1], "preview-error-name")
        self.adb("shell", "input", "text", "Emotion%sQA%sPreview")
        self.key("KEYCODE_BACK")
        source_before = self.http_count("emotion-preview-error.m3u", 200)
        self.select(("Load my channels", "Charger mes chaînes"))
        # Essai 8 : valider le lien revient directement sur Chaînes (la liste
        # existante reste affichée, l'import continue en arrière-plan).
        self.wait_labels(IMPORT_READY, timeout=60)
        if self.http_count("emotion-preview-error.m3u", 200) <= source_before:
            raise RuntimeError("Import de la source d'erreur sans nouveau HTTP 200")
        self.select(("Close", "Fermer"))
        root = self.ready()
        # Paysage (téléphone comme TV) : la colonne des groupes est visible.
        groups = self.group_nodes(root, "Emotion QA Preview")
        if not groups or groups[0][2] != 2:
            raise RuntimeError("La source dédiée n'expose pas son groupe exact de deux chaînes")
        self.select((groups[0][1],))
        bad_label = self.channel_label("Emotion QA Error")
        self.select((bad_label,), activate=False)
        pid = self.require_alive()
        root = self.wait_labels(PREVIEW_ERROR, timeout=45)
        if not self.matching(root, RETRY):
            raise RuntimeError("« Lecture indisponible » visible sans « Réessayer »")
        if self.matching(root, ("En direct",)):
            raise RuntimeError("« En direct » affiché alors que la vidéo ne joue pas")
        if self.http_count(bad_path, 404) < 1:
            raise RuntimeError("L'état d'erreur ne correspond à aucune vraie réponse média 404")
        self.capture("preview-error-before-retry")
        before = self.quiet_http_count(bad_path, 404)
        self.select(RETRY)
        deadline = time.monotonic() + 20
        while self.http_count(bad_path, 404) <= before and time.monotonic() < deadline:
            self.require_alive()
            time.sleep(0.25)
        after = self.http_count(bad_path, 404)
        if after <= before:
            raise RuntimeError("Réessayer n'a provoqué aucune nouvelle requête HTTP vers le flux 404")
        self.wait_labels(PREVIEW_ERROR, timeout=45)
        self.capture("preview-error-after-retry")
        # L'erreur vidéo ne doit pas capturer toute la navigation. Exercer
        # réellement Home puis Retour avant de choisir l'autre chaîne.
        self.select(HOME_ENTRY)
        root = self.wait_labels(MENU[4])
        if any(not self.matching(root, labels) for labels in MENU):
            raise RuntimeError("Navigation Home bloquée après l'erreur d'aperçu")
        self.capture("preview-error-home-usable")
        self.key("KEYCODE_BACK")
        self.wait_labels(PREVIEW_ERROR, timeout=45)
        self.capture("preview-error-returned-to-list")
        # Changer de chaîne dans la liste (toucher, ou flèches sur TV).
        good_label = self.channel_label("Emotion QA Recovery")
        valid_before = self.media_count("direct.ts")
        self.select((good_label,), activate=False)
        preview_label = ("Aperçu vidéo de Emotion QA Recovery",)
        root = self.wait_labels(preview_label, timeout=30)
        area = self.bounds(self.matching(root, preview_label)[0])
        recovered = self.prove_media("direct.ts", valid_before, "preview-error-recovery",
                                     bounds=area, fullscreen=False)
        if self.require_alive() != pid:
            raise RuntimeError("Le processus a changé entre erreur d'aperçu et récupération")
        # Finir sur un écran sans lecteur pour que la collecte XML finale
        # n'attribue pas une limite UIAutomator à la preuve vidéo déjà obtenue.
        self.select(HOME_ENTRY)
        root = self.wait_labels(MENU[4])
        if any(not self.matching(root, labels) for labels in MENU):
            raise RuntimeError("Home inutilisable après la récupération vidéo")
        return {"source": "Emotion QA Preview", "sourceLiveCount": 2,
                "sourceActivationProof": "Named group contains the two dedicated channels",
                "http404BeforeRetry": before, "http404AfterRetry": after,
                "quietSecondsBeforeRetry": 2, "sameProcess": pid,
                "homeUsableDuringFailure": True, "returnedToChannelList": True,
                "recovery": recovered}

    def locked(self):
        self.fixture_lock(True)
        self.launch()
        root = self.wait_labels(LOCKED)
        if self.matching(root, ADD + MENU[4] + CHANNELS + ALL_CHANNELS):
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
        if self.matching(root, ADD + MENU[4] + CHANNELS + ALL_CHANNELS):
            raise RuntimeError("Verrou inconnu traité comme désactivé")
        self.capture("retry-storage-error")
        self.select(RETRY)
        root = self.wait_labels(LOCK_ERROR)
        if self.matching(root, ADD + MENU[4] + CHANNELS + ALL_CHANNELS):
            raise RuntimeError("Réessayer a ouvert l'accueil malgré le stockage invalide")
        return "Erreur de stockage visible; Réessayer relance sans ouvrir un verrou inconnu"

    def run(self):
        self.resolve_activity()
        self.adb("logcat", "-c")
        self.case("01-cold-offline-channels", lambda: self.cold(False))
        if self.results[-1]["status"] != "not_executed":
            self.case("01b-offline-add-form", self.open_add_form)
        self.case("02-cold-online-channels", lambda: self.cold(True))
        self.case("02b-online-add-form", self.open_add_form)
        # Premier lancement filmé (données effacées), ouverture animée.
        self.case("02c-launch-video-first", lambda: self.launch_video(
            "launch-first-animated", animated=True, clear=True))
        self.case("03-background-resume", self.resume)
        imported = self.case("04-import-authorized-list", self.import_list)
        if imported:
            if self.profile == "phone":
                try:
                    self.case("04b-channels-phone-320dp", lambda: self.channels_layout(320))
                    self.case("04c-channels-phone-390dp", lambda: self.channels_layout(390))
                finally:
                    self.adb("shell", "wm", "size", "780x1688")
                    self.adb("shell", "wm", "density", "320")
            else:
                self.case("04b-channels-tv-three-columns", self.channels_layout)
            # Liste chargée : lancement filmé jusqu'à Chaînes rempli, puis la
            # même chose en mouvement réduit (logo fixe bref).
            self.case("04d-launch-video-loaded", lambda: self.launch_video(
                "launch-loaded-animated", animated=True))
            self.case("04e-launch-video-reduced", lambda: self.launch_video(
                "launch-loaded-reduced", animated=False))
            if self.profile == "phone":
                self.case("04f-phone-landscape-locked", self.phone_landscape_locked)
            self.case("04g-home-refresh", self.home_refresh)
            # Démarrage avec liste enregistrée : données locales tout de suite,
            # en ligne puis hors ligne ; première image et Chaînes utilisable
            # mesurées séparément, sur l'appareil.
            self.case("04h-demarrage-liste-enregistree-en-ligne",
                      lambda: self.saved_list_start(True, minimum=2))
            self.case("04i-demarrage-liste-enregistree-hors-ligne",
                      lambda: self.saved_list_start(False, minimum=2))
            for index, name in enumerate(("direct", "films", "series", "sports", "playlists")):
                self.case(f"05-{index}-{name}", lambda i=index: self.destination(i))
            self.case("06-fixed-menu", self.pinned_menu)
            self.case("07-catalogue-background-resume", lambda: self.resume(loaded=True))
            self.case("07-preview-fullscreen-back", self.preview_fullscreen_back)
            for kind in ("direct", "film", "episode", "sports"):
                played = self.case("07-playback-" + kind, lambda k=kind: self.playback(k))
                if played and kind == "film":
                    self.case("07-film-background-return", self.resume_from_video)
        else:
            self.results.append({"case": "catalogue-navigation", "status": "blocked",
                                 "reason": "Import non prouvé; aucune validation inventée"})
        self.case("07-preview-error-retry-and-change", self.preview_error_retry)
        if imported:
            self.case("07-import-echec-puis-reprise", self.import_failure_retry)
        self.case("08-lock-cold-background-back", self.locked)
        self.case("09-storage-error-retry-closed", self.retry_failed_storage)
        self.network(True)
        # Essai 8 (installation propre à chaque fois) : Mes listes et son fond,
        # puis la vidéo « nouvelle liste lente » et le démarrage d'une grande
        # liste enregistrée (en ligne filmé, hors ligne mesuré).
        self.case("10-mes-listes-vide-fond", self.lists_welcome)
        self.case("10b-mes-listes-animations-reduites", self.lists_reduced_motion)
        self.case("11-nouvelle-liste-lente-video", self.first_slow_add_video)
        # Un échec du logo ne supprime pas les mesures de redémarrage si
        # les 3 000 chaînes ont réellement été vues dans la liste.
        if self.demo_ready:
            self.case("11b-demarrage-grande-liste-en-ligne-video", lambda: self.saved_list_start(
                True, video="parcours-demarrage-liste-enregistree", minimum=3000))
            self.case("11c-demarrage-grande-liste-hors-ligne",
                      lambda: self.saved_list_start(False, minimum=3000))
        self.network(True)
        # Journal limité au PID de l'app, puis masquage des identifiants réseau.
        (self.out / "app-logcat.txt").write_text(self.app_log())
        crashes = self.adb("logcat", "-d", "-b", "crash")
        if self.package in crashes:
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

