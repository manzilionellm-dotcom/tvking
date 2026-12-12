#!/usr/bin/env python3
"""Un seul parcours synthétique, pour adapter les sélecteurs avant la série."""

import argparse
import io
import json
import os
import re
import subprocess
import time
from pathlib import Path

from PIL import Image

from playback_benchmark import Benchmark, Device, FULL, QAError, sha256, journey_verdict, script_hashes
from witness_server import write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--profile", choices=["phone", "tv"], required=True)
    parser.add_argument("--source-file", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--wait-boot-seconds", type=int, default=0)
    parser.add_argument("--expected-catalogue-count", type=int, default=603)
    args = parser.parse_args()
    os.umask(0o077)
    args.out.mkdir(parents=True, exist_ok=True)
    result = {"profile": args.profile, "qualification_attempts": 1, "synthetic_only": True,
              "apk_sha256": sha256(args.apk), "stage": "sha_check", "harness_sha256": script_hashes(),
              "fullscreen_startup_latency_measured": False, "return_startup_latency_measured": False,
              "scope": "Single path qualification before timing series; fullscreen/return observations start after their action and are not selection-to-first-image measurements."}
    device = None

    def stage(name):
        result["stage"] = name
        write_json(args.out / "qualification-progress.json", result)
        print(json.dumps({"qualification_stage": name}), flush=True)

    def screenshot(name):
        raw, _, _ = device.screenshot()
        (args.out / (name+".png")).write_bytes(raw)
        return raw

    try:
        if result["apk_sha256"] != args.expected_sha:
            raise QAError("apk_hash_mismatch")
        if args.wait_boot_seconds:
            stage("waiting_for_android_boot")
            deadline = time.monotonic()+args.wait_boot_seconds
            while time.monotonic() < deadline:
                try:
                    state = subprocess.run(["adb", "-s", args.serial, "shell", "getprop", "sys.boot_completed"],
                        capture_output=True, timeout=10)
                    if state.returncode == 0 and state.stdout.strip() == b"1":
                        break
                except subprocess.TimeoutExpired:
                    pass
                time.sleep(5)
            else:
                raise QAError("android_boot_timeout")
        stage("device_configuration")
        device = Device(args.serial, args.profile)
        device.evidence_dir = args.out
        device.shell("svc", "power", "stayon", "true")
        device.shell("settings", "put", "global", "window_animation_scale", "0")
        device.shell("settings", "put", "global", "transition_animation_scale", "0")
        device.shell("settings", "put", "global", "animator_duration_scale", "1")
        if args.profile == "phone":
            device.shell("wm", "size", "780x1688")
            device.shell("wm", "density", "320")
            device.shell("settings", "put", "system", "accelerometer_rotation", "0")
            device.shell("settings", "put", "system", "user_rotation", "1")
        else:
            device.shell("wm", "size", "1920x1080")
            device.shell("wm", "density", "240")
        device.key("KEYCODE_WAKEUP")
        device.key("KEYCODE_MENU")
        stage("installing_exact_apk")
        device.install(args.apk)
        stage("importing_synthetic_source")
        device.import_source(args.source_file)
        result["import_preparation"] = device.import_preparation
        screenshot("01-import-completed")
        result["import_complete"] = True
        result["import_count"] = device.wait_catalogue_count(args.expected_catalogue_count)
        if not result["import_count"]["entire_catalogue_count_verified"]:
            raise QAError("full_catalogue_not_imported_before_qualification")
        stage("selecting_idle_anchor")
        device.choose((device.channel("QA Idle"),), activate=False)
        roi = device.preview_box("QA Idle")
        screenshot("02-idle-selected")
        observer = Benchmark.__new__(Benchmark)
        observer.device, observer.out, observer.plan, observer.timeout = device, args.out, {}, 20
        stage("observing_preview")
        result["preview"] = observer.observe(device.selection("QA Witness B"), roi, "B", "03-preview")
        result["preview_selection"] = device.selection_state("QA Witness B")
        result["preview_selection_verified"] = result["preview_selection"]["verified"]
        if not result["preview_selection_verified"]:
            result["preview"].update(unqualified_observer_status=result["preview"]["status"],
                status="observation_failed", failure="input_selection_not_verified")
            raise QAError("input_selection_not_verified")
        screenshot("04-preview-end-state")
        stage("opening_fullscreen")
        if args.profile == "tv":
            device.key("KEYCODE_DPAD_CENTER")
        else:
            device.choose(FULL)
        time.sleep(2)
        raw = screenshot("05-fullscreen-open")
        width, height = Image.open(io.BytesIO(raw)).size
        result["fullscreen"] = observer.observe(lambda: None, [0, 0, width, height], "B", "06-fullscreen", allow_initial=True)
        stage("returning_to_same_channel")
        device.key("KEYCODE_BACK")
        label = device.channel("QA Witness B")
        tree = device.wait((label,))
        node = device.matches(tree, (label,))[0]
        result["return"] = {"same_selected_channel": node.get("selected") == "true",
                            "same_focused_channel": node.get("focused") == "true" if args.profile == "tv" else None}
        stage("observing_return_preview")
        back_roi = device.preview_box("QA Witness B")
        result["return_preview"] = observer.observe(lambda: None, back_roi, "B", "08-return-preview", allow_initial=True)
        screenshot("07-return")
        result["sequence_completed"] = True
        result["status"] = journey_verdict(result["preview"]["status"], result["fullscreen"]["status"],
            result["return_preview"]["status"], result["return"]["same_selected_channel"], result["return"]["same_focused_channel"])
        if result["status"] == "pass" and not result["import_count"]["entire_catalogue_count_verified"]:
            result["status"] = "partial"
        stage("completed")
    except QAError as error:
        result.update(status="blocked", failure=str(error))
        if device is not None:
            try:
                screenshot("blocked-ui")
            except Exception:
                pass
        print(json.dumps({"qualification_status": "blocked", "stage": result["stage"], "failure": str(error)}), flush=True)
    except Exception as error:
        result.update(status="harness_error", failure=type(error).__name__)
        print(json.dumps({"qualification_status": "harness_error", "stage": result["stage"], "failure": type(error).__name__}), flush=True)
    finally:
        if device is not None:
            result["import_preparation"] = device.import_preparation
        write_json(args.out / "qualification.json", result)
        if device is not None:
            device.stop()


if __name__ == "__main__":
    main()
