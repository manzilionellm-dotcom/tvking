"""Black-box launch measurements with an interactive home and a visible reply."""
import hashlib
import json
import math
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path
from xml.etree import ElementTree as ET

from labui import safe_screen, PACKAGE, adb, isolate_app, launch, locate, press

base, candidate, dest = map(Path, sys.argv[1:])
rows = []
LIMIT = 26


def save(name, data):
    (dest/name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def install(apk, fresh):
    if fresh:
        subprocess.run(["adb", "uninstall", PACKAGE], capture_output=True)
    adb("install", "-r", str(apk), timeout=120)
    isolate_app()
    # Mesures des autres lancements indépendantes du dialogue Android.
    subprocess.run(["adb", "shell", "pm", "revoke", PACKAGE,
                    "android.permission.POST_NOTIFICATIONS"], capture_output=True)
    subprocess.run(["adb", "shell", "pm", "set-permission-flags", PACKAGE,
                    "android.permission.POST_NOTIFICATIONS", "user-set", "user-fixed"],
                   capture_output=True)


def probe(kind):
    if kind == "warm":
        if not adb("shell", "pidof", PACKAGE):
            raise ValueError("warm process absent before launch")
        adb("shell", "input", "keyevent", "KEYCODE_HOME")
    else:
        adb("shell", "am", "force-stop", PACKAGE)
    start = time.monotonic()
    launch()
    press(r"Add an M3U list|Ajouter une liste M3U", LIMIT)
    locate(r"My own source|Ma source perso", 10)
    elapsed = round((time.monotonic()-start)*1000)
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    return elapsed


def record(variant, kind, network):
    row = dict(version=variant, kind=kind, network=network)
    try:
        row["home_response_ms"] = probe(kind)
        row["status"] = "ok"
    except (subprocess.SubprocessError, ValueError, IndexError, TimeoutError, ET.ParseError) as exc:
        row.update(status="failed", error=type(exc).__name__, ui=safe_screen())
        # Seulement les types d'erreur et cadres Java du crash du LAB.
        log = adb("logcat", "-d", "-b", "crash", "-v", "brief", "-t", "100")
        if PACKAGE in log:
            row["android_frames"] = re.findall(r'(?:\bat |Caused by: )([A-Za-z_$][\w.$<>]+)', log)[:18]
    rows.append(row)
    save("launch-trials.json", rows)
    return row["status"]


def write_legacy_marker():
    # Injection isolée du défaut de type dans le bac Android de l'émulateur.
    # Les listes, les favoris et les réglages de sécurité ne sont jamais écrasés.
    adb("shell", "am", "force-stop", PACKAGE)
    path = "/data/user/0/" + PACKAGE + "/shared_prefs/FlutterSharedPreferences.xml"
    tree = ET.fromstring(adb("shell", "cat", path))
    key = "flutter.onboarding.completed.v1"
    for child in list(tree):
        if child.get("name") == key:
            tree.remove(child)
    ET.SubElement(tree, "string", {"name":key}).text = "fixture"
    subprocess.run(["adb","shell","tee",path], input=ET.tostring(tree), stdout=subprocess.DEVNULL,check=True)
    return path


apks = {"baseline":base, "candidate":candidate}
save("inputs.json", {key:hashlib.file_digest(path.open("rb"),"sha256").hexdigest()
                      for key,path in apks.items()})
for group, order in enumerate((("baseline","candidate"),("candidate","baseline"))):
    for version in order:
        install(apks[version], True)
        for kind in ("cold","warm"):
            for trial in range(15):
                status = record(version,kind,"external-services-denied")
                if status != "ok" and trial == 0:
                    # D'autres parcours doivent rester mesurables en cas de défaut durable.
                    if record(version,kind,"external-services-denied") != "ok":
                        break
        if group == 0:
            adb("shell","svc","wifi","disable")
            adb("shell","svc","data","disable")
            record(version,"cold","offline")
            adb("shell","svc","wifi","enable")
            adb("shell","svc","data","enable")
            adb("emu","network","delay","edge")
            record(version,"cold","edge-latency-external-services-denied")
            adb("emu","network","delay","none")
install(base, True)
record("baseline","cold","before-corrupt-marker")
try:
    path = write_legacy_marker()
    record("baseline","cold","corrupt-marker")
    install(candidate, False)
    record("candidate","cold","upgrade-corrupt-marker")
    contents = ET.fromstring(adb("shell","cat",path))
    repaired = any(node.tag=="boolean" and node.get("name")=="flutter.onboarding.completed.v1"
                   and node.get("value")=="true" for node in contents)
    save("marker-upgrade.json",dict(marker_repaired=repaired))
except (subprocess.SubprocessError, ValueError, ET.ParseError) as exc:
    save("marker-upgrade.json",dict(error=type(exc).__name__))
summary = []
for group in sorted({(r['version'],r['kind'],r['network']) for r in rows}):
    bucket=[r for r in rows if (r['version'],r['kind'],r['network'])==group]
    values=sorted(r['home_response_ms'] for r in bucket if r['status']=='ok')
    summary.append(dict(version=group[0],kind=group[1],network=group[2],n=len(bucket),ok=len(values),
                        median_ms=statistics.median(values) if values else None,
                        p95_ms=values[math.ceil(.95*len(values))-1] if values else None,
                        worst_ms=max(values,default=None)))
save("launch-summary.json",summary)
from upgrade_data import check
try:
    check(base,candidate,dest,install)
except Exception as error:
    save("populated-upgrade.json",dict(status="unverified",error=type(error).__name__,ui=safe_screen()))
if any(r["status"]!="ok" and r["version"]=="candidate" for r in rows):
    sys.exit(1)
