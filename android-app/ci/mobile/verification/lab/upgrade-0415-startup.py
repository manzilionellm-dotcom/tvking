"""Mesurer la réponse du véritable bouton Favoris sur la .15 mise à jour depuis la .14."""
import importlib.util
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from xml.etree import ElementTree as ET

from first_anr import Watch, fields
from upgrade_data import PREF_KEY, PREFIX

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("startup_stable", HERE / "startup-stable.py")
startup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(startup)
PACKAGE = startup.LAB
EDITION = "0.4.15-after-0.4.14"


def write(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2) + "\n")
    temp.replace(path)


def install_stamp():
    state = startup.adb("shell", "dumpsys", "package", PACKAGE)
    return dict(uid=re.search(r"\b(?:userId|appId)=(\d+)", state)[1],
                first_install=re.search(r"\bfirstInstallTime=([^\n]+)", state)[1].strip(),
                boot_id=startup.adb("shell", "cat", "/proc/sys/kernel/random/boot_id").strip())


def fixture():
    # Lire les valeurs identifiantes, sans changer la base ni le processus mesuré.
    root = "/data/user/0/" + PACKAGE
    counts = startup.adb("shell", "/data/local/tmp/seven-lab-compat", "verify", root + "/app_flutter/tv_king.db")
    xml = ET.fromstring(startup.adb("shell", "cat", root + "/shared_prefs/FlutterSharedPreferences.xml"))
    entry = xml.find(f"string[@name='{PREF_KEY}']")
    data = [json.loads(x) for x in json.loads(entry.text.removeprefix(PREFIX))] if entry is not None else []
    positions = [x.get("positionMs") for x in data if x.get("key") == "lab.film"]
    return dict(playlist_channel_favorite_counts=counts, film_positions_ms=positions,
                ok=counts == "1,1,1" and positions == [73000])


def events_since(anchor, stream, path):
    package = re.escape(PACKAGE)
    pattern = re.compile(r"^\s*(\d+\.\d+)\s+.*?am_anr\s*:\s*\[\s*\d+\s*,\s*(\d+)\s*,\s*" + package + r"\s*,")
    with path.open("w") as handle:
        for line in stream:
            m = pattern.search(line)
            if m and float(m[1]) >= float(anchor):
                print(json.dumps(dict(android_epoch=m[1], pid=int(m[2]), event=fields(line))), file=handle, flush=True)


def main():
    old, new, dest = map(Path, sys.argv[1:])
    if (startup.adb("shell", "getprop", "ro.build.version.sdk") != "35" or
            startup.adb("shell", "getprop", "ro.kernel.qemu") != "1"):
        raise RuntimeError("Émulateur Android 15 requis")
    planned = json.loads((dest / "pair-identities.json").read_text())
    source = startup.install(old, PACKAGE, fresh=True)
    if source["sha256"] != planned["before"]["sha256"] or source["versionCode"] != 1795900020:
        raise RuntimeError("Version .14 installée inattendue")
    startup.fixture_db("seed", source)
    first = install_stamp()
    snapshots = {"before_upgrade": fixture()}
    write(dest / "migration-fixture.json", snapshots)
    if not snapshots["before_upgrade"]["ok"]:
        raise RuntimeError("État initial de la liste, du favori ou de la progression invalide")
    # startup.install(fresh=False) appelle adb install -r et vérifie le SHA du base.apk installé.
    candidate = startup.install(new, PACKAGE, fresh=False)
    if candidate["sha256"] != planned["after"]["sha256"] or candidate["versionCode"] != 1795900021:
        raise RuntimeError("Version .15 installée inattendue")
    updated = install_stamp()
    write(dest / "installed-upgrade.json", dict(before=source, after=candidate, initial=first, updated=updated))
    snapshots["after_upgrade"] = fixture()
    write(dest / "migration-fixture.json", snapshots)
    if updated != first or not snapshots["after_upgrade"]["ok"]:
        raise RuntimeError("Identité de l’installation ou état de migration modifiés")

    watch = Watch(dest, candidate)
    journal = subprocess.Popen(["adb", "logcat", "-b", "events", "-T", watch.anchor, "-v", "epoch",
                                "am_anr:I", "*:S"], stdout=subprocess.PIPE, text=True)
    eventfile = dest / "package-anrs.jsonl"
    reader = threading.Thread(target=events_since, args=(watch.anchor, journal.stdout, eventfile), daemon=True)
    reader.start()
    rows = []
    paused = False
    healthy = True
    try:
        for number in range(1, 31):
            for mode in ("cold", "warm"):
                if watch.started.is_set() and not paused:
                    # Laisser les piles du premier ANR arriver avant un nouvel arrêt à froid.
                    watch.done.wait(150)
                    paused = True
                try:
                    row = startup.one(EDITION, candidate, "favorites", mode, number, "upgrade")
                except (OSError, RuntimeError, ValueError, *startup.TRANSIENT) as exc:
                    row = dict(phase="upgrade", edition=EDITION, mode=mode, round=number, action="favorites",
                               sha256=candidate["sha256"], status="failed", reason="harness_" + type(exc).__name__)
                rows.append(row)
                with (dest / "startup-trials.jsonl").open("a") as handle:
                    print(json.dumps(row), file=handle)
                startup.save(dest, rows, {EDITION: candidate})
                print("Essai", number, mode, row["status"], row.get("home_response_ms", row.get("reason")), flush=True)
                healthy = healthy and journal.poll() is None and reader.is_alive()
            if number in (1, 5, 15, 30):
                snapshots[f"after_pair_{number}"] = fixture()
                write(dest / "migration-fixture.json", snapshots)
    finally:
        watch.finish()
        time.sleep(.5)
        healthy = healthy and journal.poll() is None and reader.is_alive()
        journal.terminate()
        try:
            journal.wait(timeout=5)
        except subprocess.TimeoutExpired:
            journal.kill()
            journal.wait(timeout=5)
        reader.join(timeout=5)
        healthy = healthy and not reader.is_alive()
        events = [json.loads(x) for x in eventfile.read_text().splitlines()]
        preserved = all(v["ok"] for v in snapshots.values()) and first == install_stamp()
        counts = {mode: sum(row["mode"] == mode for row in rows) for mode in ("cold","warm")}
        ok = (counts == {"cold": 30, "warm": 30} and all(row["status"] == "pass" for row in rows)
              and preserved and healthy and not events and not watch.started.is_set())
        report = dict(expected_per_mode=30, attempts=counts, all_gestures_and_migration_passed=ok,
                      fixture_preserved=preserved, event_journal_continuous=healthy,
                      package_anr_events=len(events), first_anr_seen=watch.started.is_set(),
                      first_trace_file=(dest/"first-package-anr.json").exists(), apk_sha256=candidate["sha256"])
        write(dest / "migration-startup-verdict.json", report)
        print(json.dumps(report), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
