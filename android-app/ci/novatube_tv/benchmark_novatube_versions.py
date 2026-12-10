"""Compares release bundles on one already-booted, offline Android emulator."""
import json
import os
import re
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from benchmark_launcher import foreground, install, process, run, shell

PACKAGE = "com.sevenmotion.novatube.tv"
ORDER = ("1.0.4", "1.0.5", "1.0.5", "1.0.4", "1.0.5", "1.0.4", "1.0.4", "1.0.5")
SAMPLES = 3


def controls():
    path = "/data/local/tmp/novatube-ab-window.xml"
    run("adb", "shell", "rm", "-f", path)
    run("adb", "shell", "uiautomator", "dump", path, timeout=9)
    nodes = ET.fromstring(run("adb", "exec-out", "cat", path)).iter("node")
    return [node.attrib for node in nodes if node.get("package") == PACKAGE]


def cold(app, tag, check_navigation):
    shell("am", "force-stop", PACKAGE)
    if process(PACKAGE):
        raise RuntimeError("Force-stop did not terminate the process")
    # One shell session sets the device-clock reference just before ActivityManager.
    before = time.monotonic()
    cmd = (
        f"log -p i -t NOVA_AB {tag} && am start -W -a android.intent.action.MAIN "
        f"-c android.intent.category.{app['launcher_category']} -f 0x10200000 -n {app['component']}"
    )
    fields = dict(re.findall(r"^([A-Za-z]+):\s*(.*?)\s*$", shell(cmd), re.M))
    if fields.get("Status") != "ok" or fields.get("LaunchState") != "COLD":
        raise RuntimeError("Android did not classify this launch as COLD")
    result = {"activity_total_ms": int(fields["TotalTime"]), "activity_wait_ms": int(fields["WaitTime"])}
    pid = process(PACKAGE)
    if not pid or not foreground(PACKAGE):
        raise RuntimeError("Process or resumed activity missing after start")
    result["first_flutter_frame_ms"] = None
    deadline = before + 20
    while time.monotonic() < deadline:
        log = run("adb", "logcat", "-d", "-v", "epoch", "-s", "NOVA_AB:I", "flutter:I", "*:S")
        # Match the user's app PID as well as a fresh trial tag, never a previous session.
        start = re.search(rf"^(\d+\.\d+)\s+.*?\bNOVA_AB\s*:\s*{tag}\s*$", log, re.M)
        if start:
            frame = re.search(rf"^(\d+\.\d+)\s+{re.escape(pid)}\s+\d+\s+\w\s+flutter\s*:"
                              r".*\[ZunoStartup\].*\bframe\.rasterized\b", log[start.end():], re.M)
            if frame:
                delay = round((float(frame[1]) - float(start[1])) * 1000)
                if delay >= 0:
                    result["first_flutter_frame_ms"] = delay
                    break
        time.sleep(0.2)
    # UIAutomator waits for an idle accessibility window. This is an upper bound,
    # never the exact instant the first usable controls appeared.
    result["controls_observed_upper_bound_ms"] = None
    try:
        nodes = controls()
        if any(node.get("enabled") == "true" and node.get("clickable") == "true"
               and re.search(r"m3u|xtream", node.get("text", "") + " " + node.get("content-desc", ""), re.I)
               for node in nodes):
            result["controls_observed_upper_bound_ms"] = round((time.monotonic() - before) * 1000)
        if check_navigation and result["controls_observed_upper_bound_ms"] is not None:
            shell("input", "keyevent", "KEYCODE_DPAD_CENTER")
            result["dpad_opened_text_form"] = any(n.get("class") == "android.widget.EditText" for n in controls())
    except (RuntimeError, subprocess.SubprocessError, ET.ParseError):
        result["accessibility_probe_unavailable"] = True
    return result


def main():
    primary, output, _, image = sys.argv[1:]
    binaries = {"1.0.4": Path(primary), "1.0.5": Path(os.environ["CANDIDATE_APK"])}
    path = Path(output) / "paired-launch.json"
    report = {"image": image, "fingerprint": shell("getprop", "ro.build.fingerprint"),
              "device_memory": shell("head", "-1", "/proc/meminfo"), "blocks": ORDER,
              "trials_per_block": SAMPLES, "warmup_per_install": 1, "package": PACKAGE,
              "network": "loopback only", "apps": {}, "trials": [], "summary": {}}
    for block, version in enumerate(ORDER, 1):
        if block > 1:
            run("adb", "uninstall", PACKAGE)
        app = install(PACKAGE, binaries[version])
        if app["version_name"] != version:
            raise RuntimeError("Bundle version mismatch")
        report["apps"][version] = app
        if len({a["signer_sha256"] for a in report["apps"].values()}) != 1:
            raise RuntimeError("The releases were not signed with the same test key")
        for sample in range(SAMPLES + 1):
            row = {"block": block, "sample": sample, "version": version, "warmup": sample == 0}
            try:
                row.update(cold(app, f"B{block}_S{sample}", sample == SAMPLES))
            except (RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as err:
                row["error"] = str(err)[:160]
            report["trials"].append(row)
            path.write_text(json.dumps(report, indent=2))
            # BootGuard resets after eight seconds of stable operation after rasterization.
            time.sleep(9)
    for version in binaries:
        rows = [r for r in report["trials"] if r["version"] == version and not r["warmup"] and "error" not in r]
        summary = report["summary"][version] = {"valid_cold": len(rows)}
        for key in ("activity_total_ms", "first_flutter_frame_ms", "controls_observed_upper_bound_ms"):
            values = [r[key] for r in rows if r.get(key) is not None]
            summary[key] = {"n": len(values), "median": statistics.median(values) if values else None}
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["summary"], indent=2))
    if min(s["valid_cold"] for s in report["summary"].values()) < 10:
        raise SystemExit("Fewer than ten cold launches validated for one release")


if __name__ == "__main__":
    main()
