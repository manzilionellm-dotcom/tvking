#!/usr/bin/env python3
"""Try normal playlist onboarding in the already installed official competitors.

Outputs the first observed blocker or actual video results per app. Requires
the same booted, isolated emulator and launch.json as benchmark_launcher.py.
"""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import re
import subprocess
import time
from types import SimpleNamespace
import xml.etree.ElementTree as ET

from PIL import Image

from channel_failure_benchmark import PLAYLIST, PORT, TITLES, Scenario, exercise, fixture, observe


def normalize(value):
    return " ".join(re.findall(r"[a-z0-9]+", value.lower()))


def visible(ui):
    controls = {}
    editor = None
    try:
        ui.adb("shell", "uiautomator", "dump", "/sdcard/qa-playback-ui.xml", timeout=10)
        markup = ui.adb("exec-out", "cat", "/sdcard/qa-playback-ui.xml")
        for el in ET.fromstring(markup).iter("node"):
            bounds = list(map(int, re.findall(r"\d+", el.get("bounds", ""))))
            if len(bounds) != 4 or el.get("enabled") == "false" or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
                continue
            point = ((bounds[0]+bounds[2])//2, (bounds[1]+bounds[3])//2)
            for label in (el.get("text", ""), el.get("content-desc", "")):
                if normalize(label):
                    controls[normalize(label)] = point
            if el.get("class", "").endswith("EditText"):
                editor = point
    except (ET.ParseError, subprocess.SubprocessError):
        pass
    image = ui.adb("exec-out", "screencap", "-p", binary=True, timeout=10)
    with Image.open(io.BytesIO(image)) as bitmap:
        rendered = io.BytesIO()
        bitmap.convert("RGB").save(rendered, format="PNG")
    tsv = subprocess.check_output(["tesseract", "stdin", "stdout", "--psm", "11", "tsv"],
                                  input=rendered.getvalue(), stderr=subprocess.DEVNULL, timeout=12).decode()
    lines = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        if not (row["text"] or "").strip():
            continue
        location = tuple(row[k] for k in ("block_num", "par_num", "line_num"))
        left, top, width, height = (int(row[k]) for k in ("left", "top", "width", "height"))
        lines.setdefault(location, []).append((row["text"], left, top, left+width, top+height))
    for line in lines.values():
        label = normalize(" ".join(w[0] for w in line))
        point = ((min(w[1] for w in line) + max(w[3] for w in line))//2,
                 (min(w[2] for w in line) + max(w[4] for w in line))//2)
        controls.setdefault(label, point)
    return controls, editor


def prepare(ui, component, report):
    ui.adb("shell", "am", "force-stop", ui.package)
    ui.adb("shell", "am", "start", "-W", "-n", component)
    typed = False
    submitted = False
    report["onboarding_actions"] = []
    last_action, repeats = None, 0
    for _ in range(22):
        controls, editor = visible(ui)
        page = " ".join(controls)
        # A fresh player may display a terms/purchase/remote playlist screen.
        # Record the observed screen type without storing device IDs or QR codes.
        if re.search(r"indemnif|terms (of (use|service)|and conditions)|accept the terms|agree to the terms", page):
            raise RuntimeError("The installed player displayed a terms-acceptance screen")
        if re.search(r"upload (your |a )?playlist|siptv (app|eu) mylist|no playlist added|playlist upload", page):
            raise RuntimeError("The installed player directed playlist provisioning to its external service")
        if re.search(r"service unavailable|unable to connect|network (unavailable|error)|connection failed|check your internet", page):
            raise RuntimeError("The player reported a network error in the isolated lab")
        point = controls.get(normalize(TITLES["A"]))
        if point:
            start = time.monotonic()
            ui.adb("shell", "input", "tap", *map(str, point))
            observed = observe(ui, start, 25, "A") | {"opening_metric": "channel-selection-to-fullscreen"}
            if observed["motion_upper_s"] is not None:
                return observed
            raise RuntimeError("Player selected the fixture but rendered no verified moving channel A")
        action = None
        if editor is not None and not typed and any(marker in page for marker in ("url", "address", "m3u")):
            ui.adb("shell", "input", "tap", *map(str, editor))
            ui.adb("shell", "input", "text", PLAYLIST)
            ui.key("KEYCODE_ENTER", .7)
            action = "enter synthetic playlist URL"
            typed = True
        else:
            labels = ("add playlist", "add your playlist", "m3u playlist", "playlist type", "enter url", "m3u url", "playlist url")
            if typed:
                labels = ("next", "done", "finish", "save", "all channels", "tv guide", "channels", "live tv")
            for label in labels:
                if label in controls:
                    ui.adb("shell", "input", "tap", *map(str, controls[label]))
                    action = label
                    submitted |= typed
                    break
        if action is None:
            action = "no local playlist control"
            if submitted:
                moving = observe(ui, time.monotonic(), 3, "A")
                if moving["motion_upper_s"] is not None:
                    return moving | {"opening_metric": "post-wizard probe, excluded"}
        event = (action, tuple(sorted(controls)))
        repeats = repeats + 1 if event == last_action else 0
        last_action = event
        report["onboarding_actions"].append(action)
        if repeats >= 2:
            raise RuntimeError("No accessible local playlist entry or progress at: " + action)
        time.sleep(1)
    raise RuntimeError("Playlist wizard did not reach the generated first channel")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    launched = json.loads((args.output / "launch.json").read_text())
    out = args.output / "competitor-playback"
    out.mkdir(exist_ok=True)
    records = {}
    for name in ("Smart IPTV", "TiviMate"):
        player = launched["apps"].get(name, {})
        record = records[name] = {"status": "unmeasured", "package": player.get("package"),
                                  "sha256": player.get("sha256"), "version": player.get("version_name"),
                                  "device": launched["device"], "fixture_channels": TITLES}
        component = player.get("component")
        if not component or player.get("unavailable"):
            record["reason"] = "Could not install or launch this player's official APK: " + str(player.get("unavailable", "no launcher"))
            continue
        dest = out / player["package"]
        dest.mkdir(exist_ok=True)
        ui = Scenario(dest, os.environ.get("ANDROID_SERIAL", "emulator-5554"), package=player["package"])
        try:
            ui.adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
            with fixture() as (evidence, lock):
                opening = prepare(ui, component, record)
                opts = SimpleNamespace(setup_wait=0, cut=45, zaps=20, next_key="KEYCODE_CHANNEL_DOWN",
                                       prev_key="KEYCODE_CHANNEL_UP")
                exercise(opts, ui, record, evidence, lock, opening=opening)
            record["status"] = "passed"
        except Exception as exc:
            record["status"] = "incomplete" if record.get("opening") else "unmeasured"
            record["reason"] = str(exc)
        finally:
            subprocess.run(["adb", "-s", ui.serial, "reverse", "--remove", f"tcp:{PORT}"], check=False)
            (out / "results.json").write_text(json.dumps(records, indent=2) + "\n")
    (out / "results.json").write_text(json.dumps(records, indent=2) + "\n")
    print(json.dumps({name: [r["status"], r.get("reason")] for name, r in records.items()}))


if __name__ == "__main__":
    main()
