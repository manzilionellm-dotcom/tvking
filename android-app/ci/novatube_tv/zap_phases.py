#!/usr/bin/env python3
"""Measure twenty remote zaps and correlate rendered markers with native/Dart phases."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import statistics
import subprocess
import threading
import time

PHASES = ("audio_gate", "audio_drained", "prepare", "first_manifest", "first_segment",
          "ready", "decoder_ready", "first_render")
FIELDS = ("view", "epoch", "elapsed_ms", "open_ms", "render_ms", "dispatch_ms", "init_ms", "codec_to_render_ms", "uptime_ms", "pending", "timeout")
REQUIRED = ("before_set_url", "dart_first_frame", "audio_gate", "prepare", "ready", "first_render")
LOG_PATTERN = re.compile(r"\b[VDIWEF]\s+(NovaZapBench|NovaTubeQA|flutter)\s*:\s*(.*)")
PAIR = re.compile(r"\b([a-z][a-z0-9_]*)=([^\s,;\]]+)")


def parse_trace(tag, text):
    if tag == "flutter" and "[NovaTubeQA]" not in text:
        return None
    fields = dict(PAIR.findall(text))
    if tag == "flutter":
        if fields.get("action") != "zap_key":
            return None
        if fields.get("phase") == "before_set_url":
            phase = "before_set_url"
        elif fields.get("outcome") == "first_frame":
            phase = "dart_first_frame"
        else:
            return None
    else:
        phase = fields.get("phase") or fields.get("event")
        if phase not in PHASES:
            return None
    output = {"phase": phase}
    for key in FIELDS:
        raw = fields.get(key, "")
        if re.fullmatch(r"-?\d+", raw):
            output[key] = int(raw)
        elif key in ("pending", "timeout") and raw in ("true", "false"):
            output[key] = raw == "true"
    return output


class CapturedTraces:
    def __init__(self, serial):
        self.token = secrets.token_hex(8)
        self.windows = {}
        self.completed = set()
        self.process = subprocess.Popen(
            ["adb", "-s", serial, "logcat", "-T", "1", "-v", "threadtime", "-s",
             "NovaZapBench:I", "NovaTubeQA:V", "flutter:I"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        current = None
        for line in self.process.stdout:
            match = LOG_PATTERN.search(line)
            if not match:
                continue
            tag, text = match.groups()
            if tag == "NovaZapBench":
                marker = re.fullmatch(r"(BEGIN|END)_(\d\d)_" + self.token, text.strip())
                if marker:
                    number = int(marker[2])
                    if marker[1] == "BEGIN":
                        current = number
                        self.windows[number] = []
                    elif current == number:
                        self.completed.add(number)
                        current = None
            elif current is not None:
                event = parse_trace(tag, text)
                if event is not None:
                    self.windows[current].append(event)

    def marker(self, ui, action, number):
        ui.adb("shell", "log", "-p", "i", "-t", "NovaZapBench", f"{action}_{number:02d}_{self.token}")

    def close(self, last):
        deadline = time.monotonic() + 3
        while last and last not in self.completed and self.reader.is_alive() and time.monotonic() < deadline:
            time.sleep(.05)
        self.process.terminate()
        self.process.wait(timeout=5)
        self.reader.join(timeout=3)


def correlate(row, events, completed):
    frames = [e for e in events if e["phase"] == "dart_first_frame"]
    identities = {(e["view"], e["epoch"]) for e in frames if "view" in e and "epoch" in e}
    identity = next(iter(identities)) if len(identities) == 1 else None
    grouped = {}
    for e in events:
        phase = e["phase"]
        keyed = identity is not None and (e.get("view"), e.get("epoch")) == identity
        if phase == "before_set_url" or keyed:
            grouped.setdefault(phase, []).append(e)
    # Keep a phase only when its event is unambiguous. Link native observations
    # exclusively via the view and epoch pair reported for this Dart zap.
    unambiguous = {phase: values[0] for phase, values in grouped.items() if len(values) == 1}
    row.update(view_epoch=list(identity) if identity else None, phases=unambiguous,
               marked_window=completed, matched_events=len(events),
               ambiguous_phases=sorted(phase for phase, values in grouped.items() if len(values) > 1),
               missing_phases=[phase for phase in ("before_set_url", "dart_first_frame", *PHASES)
                               if phase not in unambiguous])
    row["valid"] = (completed and row["motion_upper_s"] is not None
                    and all(p in unambiguous for p in REQUIRED))


def http_timing(evidence, lock, start, end, target):
    with lock:
        journal = evidence.get("zap_http")
        entries = [] if journal is None else list(journal)
    result = {"http_journal_available": journal is not None}
    for kind in ("manifest", "segment"):
        stamps = [r["t"] for r in entries if r["channel"] == target and r["kind"] == kind
                  and start <= r["t"] <= end]
        result[f"http_{kind}_ms"] = round((min(stamps)-start)*1000, 1) if stamps else None
    return result


def numeric_summary(values):
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    return {"n": len(values), "median": statistics.median(values),
            "p95_nearest_rank": ordered[math.ceil(.95*len(values))-1]}


def main():
    from channel_failure_benchmark import PORT, TITLES, PlaybackUI, fixture, launch, observe, summarize

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--serial", default=os.environ.get("ANDROID_SERIAL","emulator-5554"))
    parser.add_argument("--package", default="com.sevenmotion.novatube.tv.qa")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    diagnostics = args.output / "zap-phase-session"
    diagnostics.mkdir(exist_ok=True)
    ui = PlaybackUI(diagnostics, args.serial, package=args.package)
    report = {"package": args.package, "fixture_channels": TITLES, "requested": 20,
              "required_for_row": list(REQUIRED), "trials": [], "status": "incomplete"}
    artifact = os.environ.get("BENCH_LOCAL_APK")
    if artifact and Path(artifact).is_file():
        with open(artifact, "rb") as source:
            report["apk_sha256"] = hashlib.file_digest(source, "sha256").hexdigest()
    rows = report["trials"]
    traces = None
    try:
        sdk = ui.adb("shell", "getprop", "ro.build.version.sdk").strip()
        leanback = "feature:android.software.leanback" in ui.adb("shell","pm","list","features").splitlines()
        report["device"] = {"api": sdk, "leanback": leanback}
        if sdk != "36" or not leanback:
            raise RuntimeError("The Android TV 36 comparison image is required")
        ui.adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        with fixture() as (evidence, lock):
            report["opening"] = launch(ui, 0, evidence, lock, report)
            if report["opening"].get("motion_upper_s") is None:
                raise RuntimeError("No visible baseline motion on A")
            # Replicate the reference pair's B then A calibration. These first
            # two switches must never enter the twenty measurement windows.
            calibration = report["remote_calibration"] = []
            for target, key, timeout in (("B", "KEYCODE_CHANNEL_DOWN", 8), ("A", "KEYCODE_CHANNEL_UP", 10)):
                start = time.monotonic()
                ui.adb("shell", "input", "keyevent", key)
                observed = observe(ui, start, timeout, target)
                calibration.append({"key": key, "target": target, "motion_upper_s": observed["motion_upper_s"]})
                if observed["motion_upper_s"] is None:
                    raise RuntimeError(f"Unverified remote calibration to {target}")
            traces = CapturedTraces(args.serial)
            for number in range(1, 21):
                target, key = ("B", "KEYCODE_CHANNEL_DOWN") if number % 2 else ("A", "KEYCODE_CHANNEL_UP")
                traces.marker(ui, "BEGIN", number)
                start = time.monotonic()
                try:
                    ui.adb("shell", "input", "keyevent", key)
                    optical = observe(ui, start, 15, target)
                    end = time.monotonic()
                    row = {"n": number, "target": target, "key": key, **optical,
                           **http_timing(evidence, lock, start, end, target)}
                    rows.append(row)
                finally:
                    traces.marker(ui, "END", number)
                if optical["motion_upper_s"] is None:
                    raise RuntimeError(f"No moving marker for requested channel in trial {number}")
        report["status"] = "passed"
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        if traces:
            traces.close(rows[-1]["n"] if rows else None)
        for row in rows:
            number = row["n"]
            events = traces.windows.get(number, []) if traces else []
            correlate(row, events, bool(traces and number in traces.completed))
        names = ("before_set_url", "dart_first_frame", *PHASES)
        valid = [row for row in rows if row["valid"]]
        summary = {"attempted": len(rows), "unattempted": 20-len(rows), "valid": len(valid),
                   "missing_per_phase_in_attempted": {phase: sum(phase in r["missing_phases"] for r in rows) for phase in names},
                   "missing_http_manifest_in_attempted": sum(r["http_manifest_ms"] is None for r in rows),
                   "missing_http_segment_in_attempted": sum(r["http_segment_ms"] is None for r in rows),
                   "phase_ms_on_valid_rows": {}}
        for phase in names:
            numeric = {}
            for key in ("elapsed_ms", "open_ms", "render_ms", "dispatch_ms", "init_ms", "codec_to_render_ms"):
                values = [r["phases"][phase][key] for r in valid if key in r["phases"].get(phase,{})]
                if values:
                    numeric[key] = numeric_summary(values)
            summary["phase_ms_on_valid_rows"][phase] = numeric
        report.update(zap_summary=summarize(rows), phase_summary=summary)
        if len(valid) < 10:
            report["status"] = "incomplete"
            report.setdefault("error", "Fewer than ten complete, identity-matched optical and native/Dart trials")
        (args.output/"zap-phases.json").write_text(json.dumps(report,indent=2)+"\n")
        subprocess.run(["adb","-s",args.serial,"reverse","--remove",f"tcp:{PORT}"],check=False)
    if report["status"] != "passed":
        raise SystemExit(report.get("error", "Incomplete measurements"))


if __name__ == "__main__":
    main()
