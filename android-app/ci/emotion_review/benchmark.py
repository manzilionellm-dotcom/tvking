#!/usr/bin/env python3
"""Compare deux APK non instrumentés sur le même AVD, avec sondage UI explicite.

Trois démarrages à données vierges et un import de chaque taille par package.
Les durées incluent ADB/UIAutomator ; ce ne sont pas des temps natifs purs.
Les données privées ne sont effacées que dans les paquets de test de cet AVD.
"""

import argparse
import hashlib
import json
import os
import re
import statistics
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from smoke import ADD, BASELINE_PACKAGE, CHANNELS, HOME_ENTRY, LOCKED, LOCK_ERROR, MENU, PACKAGE, Smoke, normal


CANDIDATE_LABEL = f"candidate{int(os.environ.get('EMOTION_EXPECTED_VERSION_CODE', '12'))}"

def fixtures(directory):
    small = (directory / "emotion-authorized.m3u").read_bytes()
    files = [("small-4", "benchmark-small-4.m3u", small, 4)]
    # 30 000 : au-delà de l'ancien plafond (25 000) que l'app appliquait
    # quand la RAM du téléphone n'était pas lue — vu sur un vrai téléphone.
    for count in (5000, 25000, 30000):
        lines = ["#EXTM3U"]
        for index in range(count):
            name = "Emotion QA Direct" if index == 0 else f"Emotion ZBench {index:05d}"
            group = "Emotion QA Live" if index == 0 else f"Emotion Bench group {index // 100:03d}"
            lines.extend((f'#EXTINF:-1 tvg-id="emotion.bench.{index}" group-title="{group}",{name}',
                          f"http://127.0.0.1:18472/direct.ts?bench={index}"))
        files.append((f"large-{count}", f"benchmark-large-{count}.m3u",
                      ("\n".join(lines)+"\n").encode(), count))
    result = []
    for name, filename, body, count in files:
        (directory / filename).write_bytes(body)
        result.append({"name": name, "file": filename, "entries": count,
                       "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()})
    return result


class Benchmark:
    def __init__(self, serial, out, profile, media_dir, http_log):
        self.out, self.profile, self.http_log = out, profile, http_log
        out.mkdir(parents=True, exist_ok=True)
        self.sources = fixtures(media_dir)
        self.clients = {}
        for label, package, entry in (("baseline5", BASELINE_PACKAGE, "legacy"),
                                      (CANDIDATE_LABEL, PACKAGE, "channels")):
            destination = out / label
            destination.mkdir(exist_ok=True)
            client = Smoke(serial, destination, profile, package=package, entry=entry)
            client.resolve_activity()
            if not client.adb("shell", "pm", "path", package).strip().startswith("package:"):
                raise RuntimeError("Les deux APK de test doivent être installés")
            self.clients[label] = client
        self.results, self.probes, self.expected_live = [], [], 0

    def reset(self, client):
        for other in self.clients.values():
            client.adb("shell", "am", "force-stop", other.package)
        output = client.adb("shell", "pm", "clear", client.package)
        if "Success" not in output:
            raise RuntimeError("Effacement des données AVD refusé : " + output[-300:])
        client.case_pids, client.last_pid = set(), ""

    def usable(self, client, root, loaded):
        if client.package not in {n.get("package") for n in root.iter("node")}:
            return False
        if client.matching(root, LOCKED + LOCK_ERROR):
            return False
        if client.entry == "legacy":
            navigation = bool(client.matching(root, MENU[4]))
            line = bool(client.matching(root, ("Emotion QA Direct",)))
        else:
            navigation = bool(client.matching(root, CHANNELS) and client.matching(root, HOME_ENTRY))
            # Sur téléphone, Groupes est le premier volet utilisable. Le
            # compteur exact prouve le chargement sans exiger un clic humain
            # supplémentaire dans la mesure du temps d'import.
            groups = client.group_nodes(root)
            line = bool(groups and groups[0][2] == self.expected_live)
        return navigation and (line and not client.matching(root, ADD) if loaded else bool(client.matching(root, ADD)))

    def probe(self, client, origin):
        started = time.monotonic()
        event = {"startMs": round((started-origin)*1000, 3)}
        remote = "/sdcard/emotion-benchmark-ui.xml"
        try:
            client.adb("shell", "rm", "-f", remote)
            proc = subprocess.run(["adb", "-s", client.serial, "shell", "uiautomator", "dump", remote],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
            message = proc.stdout.decode(errors="replace")
            if proc.returncode or "dumped to:" not in message:
                raise RuntimeError("UIAutomator sans XML frais : " + message[-500:])
            raw = client.adb("shell", "cat", remote)
            root = ET.fromstring(raw)
            event["status"] = "fresh"
            return root, raw, event
        except Exception as error:
            event.update(status="failed", error=str(error)[-1000:])
            return None, None, event
        finally:
            ended = time.monotonic()
            event.update(endMs=round((ended-origin)*1000, 3), probeMs=round((ended-started)*1000, 3))
            self.probes.append(event)

    def wait_usable(self, client, origin, timeout, loaded=False):
        last_unready_start = 0.0
        while time.monotonic() < origin + timeout:
            root, raw, event = self.probe(client, origin)
            client.require_alive()
            if root is not None and self.usable(client, root, loaded):
                event["usable"] = True
                return {"observedUsableMs": event["endMs"],
                        "lastUnreadyProbeStartMs": last_unready_start,
                        "successfulProbeMs": event["probeMs"], "probeCount": len(self.probes),
                        "totalProbeMs": round(sum(p["probeMs"] for p in self.probes), 3),
                        "alivePid": client.require_alive()}, raw
            event["usable"] = False
            last_unready_start = event["startMs"]
            if root is not None and loaded:
                later = client.matching(root, ("Later", "Plus tard", "Not now", "Pas maintenant"))
                if later:
                    x, y = client.center(client.bounds(later[0]))
                    client.adb("shell", "input", "tap", str(x), str(y))
                    event["dismissedCalibration"] = True
            time.sleep(0.2)
        raise TimeoutError(f"UI exploitable non observée dans le délai de {timeout}s")

    @staticmethod
    def tap(client, labels):
        root = client.wait_labels(labels, timeout=35)
        x, y = client.center(client.bounds(client.matching(root, labels)[0]))
        client.adb("shell", "input", "tap", str(x), str(y))

    def startup(self, client):
        origin = time.monotonic()
        output = client.adb("shell", "am", "start", "-W", "-n", client.component)
        metrics, raw = self.wait_usable(client, origin, 90)
        metrics["activityStartOutput"] = output
        return metrics, raw

    def import_source(self, client, source):
        # L'ouverture et la saisie du formulaire restent hors chrono.
        setup = time.monotonic()
        client.adb("shell", "am", "start", "-W", "-n", client.component)
        self.wait_usable(client, setup, 90)
        self.tap(client, ADD)
        root = client.wait_labels(("M3U URL", "URL M3U"), timeout=35)
        fields = client.source_fields(root)
        client.activate_source_field(fields[0], "benchmark-" + source["name"])
        client.adb("shell", "input", "text", "http://127.0.0.1:18472/" + source["file"])
        client.key("KEYCODE_BACK")
        root = client.wait_labels(("Load my channels", "Charger mes chaînes"), timeout=35)
        x, y = client.center(client.bounds(client.matching(root, ("Load my channels", "Charger mes chaînes"))[0]))
        preparation = round((time.monotonic()-setup)*1000, 3)
        self.probes = []
        self.expected_live = 2 if source["entries"] == 4 else source["entries"]
        pattern = re.compile(r'GET /' + re.escape(source["file"]) + r' [^\n]*" 200 ')
        before = len(pattern.findall(self.http_log.read_text(errors="replace")))
        origin = time.monotonic()
        client.adb("shell", "input", "tap", str(x), str(y))
        # 25 000 entrées : délai plus long, mais toujours borné et rapporté.
        metrics, raw = self.wait_usable(client, origin, 300 if source["entries"] > 5000 else 150,
                                        loaded=True)
        after = len(pattern.findall(self.http_log.read_text(errors="replace")))
        if after <= before:
            raise RuntimeError("Aucun téléchargement HTTP200 neuf de la fixture d'import")
        metrics.update(preparationMs=preparation, newPlaylistHttp200=after-before, source=source)
        return metrics, raw

    def measure(self, label, scenario, repetition, source=None):
        client = self.clients[label]
        prefix = f"{len(self.results)+1:02d}-{label}-{scenario}-{repetition}"
        result = {"version": label, "package": client.package, "scenario": scenario,
                  "repetition": repetition, "profile": self.profile}
        self.probes = []
        wall_start = time.monotonic()
        try:
            self.reset(client)
            metrics, raw = self.startup(client) if source is None else self.import_source(client, source)
            result.update(status="passed", **metrics)
            (self.out / f"{prefix}.xml").write_text(raw)
            (self.out / f"{prefix}.png").write_bytes(client.adb("exec-out", "screencap", "-p", binary=True))
            result["alivePidAfterEvidence"] = client.require_alive()
        except Exception as error:
            result.update(status="failed", error=str(error))
            try:
                client.process_diagnostics(prefix)
            except Exception as diagnostic_error:
                result["diagnosticError"] = str(diagnostic_error)
        try:
            log = client.app_log()
            (self.out / f"{prefix}-app-logcat.txt").write_text(log)
            fatal = re.search(r"(?im)^.*(?:Unhandled Exception|FATAL EXCEPTION|NoSuchMethodError|Missing type parameter|A RenderFlex overflowed).*$", log)
            if fatal:
                result.update(status="failed", runtimeError=fatal.group(0)[-600:])
            if label == CANDIDATE_LABEL and source is None and "ai.preflight.begin" in log:
                result.update(status="failed", runtimeError="Préflight GPU exécuté sur un démarrage sans liste")
        except Exception as error:
            result["logCollectionError"] = str(error)
        result["wholeCaseMsNotStartupMetric"] = round((time.monotonic()-wall_start)*1000, 3)
        (self.out / f"{prefix}-probes.json").write_text(json.dumps(self.probes, indent=2) + "\n")
        self.results.append(result)
        self.report()
        print(json.dumps({"benchmark": {k: v for k, v in result.items() if k != "activityStartOutput"}}, ensure_ascii=False), flush=True)

    def report(self):
        summary = []
        for scenario in ("cold-empty", "import-small-4", "import-large-5000", "import-large-25000",
                         "import-large-30000"):
            for label in self.clients:
                rows = [r for r in self.results if r["scenario"] == scenario and r["version"] == label]
                good = [r["observedUsableMs"] for r in rows if r["status"] == "passed"]
                summary.append({"scenario": scenario, "version": label, "attempts": len(rows),
                                "passed": len(good), "failed": len(rows)-len(good),
                                "medianObservedUsableMs": statistics.median(good) if scenario == "cold-empty" and len(good) == 3 else None,
                                "singleImportObservedMs": good[0] if scenario != "cold-empty" and len(good) == 1 else None})
        data = {"environment": "Same ephemeral Android emulator; no physical device", "profile": self.profile,
                "baselinePackage": BASELINE_PACKAGE, "candidatePackage": PACKAGE,
                "baselineSha256": "88230d1368cafc9f0321b3e4e086456b4d5c6fb5cf5e67ad48caf3d1b492372a",
                "fixtures": self.sources, "startupRepetitions": 3, "importRepetitions": 1,
                "comparisonComplete": len(self.results) == 12 and all(r["status"] == "passed" for r in self.results),
                "note25000": "25 000 entrées : candidat seul ; le témoin (essai 2) échoue déjà à 5 000 en 150 s.",
                "note30000": "30 000 entrées : candidat seul ; prouve que la liste n'est plus coupée à 25 000 (RAM lue par l'activité).",
                "protocol": [
                    "Deux APK simultanés, même AVD/image/CPU/RAM/densité ; ordre alterné entre versions.",
                    "Force-stop des deux apps et pm clear du seul paquet de test mesuré avant chaque condition.",
                    "Démarrage : monotonic avant am start jusqu'au premier XML frais avec commandes initiales utilisables.",
                    "Import : préparation exclue, monotonic avant tap Charger jusqu'au menu et à la source utilisables.",
                    "Source prête : ligne Direct dans l'ancien accueil ; groupe Toutes les chaînes et compteur exact 2/5000 dans le nouveau. Aucun clic ajouté au chrono.",
                    "Tap identique pour les deux imports, y compris TV ; télécommande testée séparément par smoke.",
                    "ADB et l'attente UIAutomator ajoutent du temps ; chaque sondage est conservé avec sa durée.",
                    "La médiane du démarrage exige trois succès ; imports n=1, sans conclusion statistique.",
                    "Captures/journaux après chrono ; wholeCaseMsNotStartupMetric n'est pas un temps de démarrage.",
                    "Échec/timeout conservé explicitement, jamais transformé en durée réussie. Sources locales autorisées.",
                ], "summary": summary, "cases": self.results}
        (self.out / "benchmark.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")

    def run(self):
        for repetition in range(1, 4):
            order = ("baseline5", CANDIDATE_LABEL) if repetition % 2 else (CANDIDATE_LABEL, "baseline5")
            for label in order:
                self.measure(label, "cold-empty", repetition)
        for index, source in enumerate(self.sources):
            order = ("baseline5", CANDIDATE_LABEL) if index % 2 == 0 else (CANDIDATE_LABEL, "baseline5")
            if source["entries"] > 5000:
                # Le témoin n'a jamais rendu 5 000 entrées utilisables en
                # 150 s : 25 000 ne mesurerait que son délai d'abandon.
                order = (CANDIDATE_LABEL,)
            for label in order:
                self.measure(label, "import-" + source["name"], 1, source)
        for client in self.clients.values():
            client.adb("shell", "am", "force-stop", client.package)
        self.clients[CANDIDATE_LABEL].adb("shell", "pm", "clear", PACKAGE)
        self.report()
        # Une comparaison historique incomplète ne supprime pas le smoke du
        # candidat : son statut exact reste dans benchmark.json.
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--serial", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--profile", choices=("phone", "tv"), required=True)
    parser.add_argument("--media-dir", required=True, type=Path)
    parser.add_argument("--http-log", required=True, type=Path)
    args = parser.parse_args()
    raise SystemExit(Benchmark(args.serial, args.out, args.profile, args.media_dir, args.http_log).run())
