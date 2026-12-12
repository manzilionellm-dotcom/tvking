#!/usr/bin/env python3
"""Three Test9 preview bursts; synthetic video proof, not an n=20 benchmark."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

SHARED = Path(__file__).resolve().parents[1] / "emotion_live_benchmark"
sys.path.insert(0, str(SHARED))

from PIL import Image
from playback_benchmark import (Benchmark, Device, PACKAGE, QAError, decode_png,
                                sha256, witness_present)
from witness_server import write_json

EXPECTED_SHA = "de6c7ee4ef7d340e6ec255281e38f943bb38fc36a2f1dfd25d2d402e0102dd4b"
EXPECTED_COMMIT = "009ca4098ef934e8729afa4f97b8fa02772faa99"
BURSTS = (("A", "B"), ("B", "A"), ("A", "B"))
COMMANDS = 19
RETENTION_SECONDS = 8


def counters(state):
    return {key: state.get(key) for key in ("active", "maxActive", "opens", "rejectedOverlap")}


def burst_commands(device, boxes, initial, final, count=COMMANDS):
    if {initial, final} != {"A", "B"} or count < 1 or count % 2 != 1:
        raise QAError("odd_alternating_burst_required")
    first, second = boxes[initial], boxes[final]
    if (not first or not second or max(first[0], second[0]) >= min(first[2], second[2])
            or abs(device.center(first)[1]-device.center(second)[1]) >
            1.5*max(first[3]-first[1], second[3]-second[1])):
        raise QAError("rapid_targets_must_be_adjacent_visible_rows")
    sequence, commands, previous = [], [], initial
    for index in range(count):
        channel = final if index % 2 == 0 else initial
        sequence.append(channel)
        if device.profile == "tv":
            direction = device.direction(boxes[previous], boxes[channel])
            if direction not in ("UP", "DOWN"):
                raise QAError("vertical_dpad_burst_required")
            commands.append("input keyevent KEYCODE_DPAD_"+direction)
        else:
            x, y = device.center(boxes[channel])
            commands.append("input tap "+str(x)+" "+str(y))
        previous = channel
    # No UIAutomator or artificial pacing between commands. An unsuccessful
    # input command stops the shell instead of silently counting as delivered.
    return "set -e; "+"; ".join(commands), sequence


def observation(observer, roi, channel, prefix):
    result = observer.observe(lambda: None, roi, channel, prefix, allow_initial=True)
    # These windows start AFTER the burst/anchor action. Do not export the
    # inherited TTFF field under a misleading selection-to-image name.
    result["post_action_first_observed_upper_ms"] = result.pop("ttff_observed_upper_ms", None)
    result["selection_to_first_image_measured"] = False
    return result


def watch_retention(observer, roi, final, initial, out, seconds=RETENTION_SECONDS):
    started = time.monotonic()
    samples, wrong_seen, absent = [], False, 0
    while time.monotonic()-started < seconds:
        raw, begin, end = observer.device.screenshot()
        frame = decode_png(raw, roi)
        final_visible, final_distance = witness_present(frame, final)
        old_visible, old_distance = witness_present(frame, initial)
        wrong_seen = wrong_seen or old_visible
        absent += not final_visible
        samples.append({"elapsed_ms": round((time.monotonic()-started)*1000, 3),
            "capture_ms": round((end-begin)/1e6, 3),
            "final_witness": final_visible, "old_witness": old_visible,
            "final_color_distance": final_distance, "old_color_distance": old_distance,
            "source": counters(observer.state())})
        if old_visible and not (out/"late-old-witness.png").exists():
            (out/"late-old-witness.png").write_bytes(raw)
        time.sleep(.25)
    write_json(out/"retention-observations.json", samples)
    return {"requested_seconds": seconds, "observed_seconds": round(time.monotonic()-started, 3),
            "capture_count": len(samples), "old_witness_seen": wrong_seen,
            "target_absent_samples": int(absent),
            "scope": "Sampled picture retention after the initial post-burst observation; interruptions shorter than captures can be missed."}


def stop_and_confirm(observer):
    # Even a missing stats file must not skip the actual force-stop command.
    try:
        before = observer.state()
    finally:
        observer.device.stop()
    observer.quiet(timeout=8)
    after = observer.state()
    deadline = time.monotonic()+1
    stable = True
    while time.monotonic() < deadline:
        current = observer.state()
        stable = stable and current.get("active") == 0 and current.get("opens") == after.get("opens")
        time.sleep(.1)
    no_main_process = not observer.device.shell("pidof", PACKAGE, check=False, timeout=5).strip()
    return {"force_stop_issued": True, "source_before_stop": counters(before),
            "source_after_stop": counters(observer.state()), "zero_active_stable_seconds": 1,
            "source_zero_and_no_reopen": stable, "main_process_absent": no_main_process,
            "confirmed": stable and no_main_process}


def verdict(row, profile):
    return "pass" if (row.get("burst_completed") is True
        and row.get("initial_video", {}).get("status") == "success"
        and row.get("immediate_video", {}).get("status") == "success"
        and row.get("late_video", {}).get("status") == "success"
        and row.get("immediate_selection", {}).get("selected") is True
        and row.get("late_selection", {}).get("selected") is True
        and (profile != "tv" or (row.get("immediate_selection", {}).get("focused") is True
                                 and row.get("late_selection", {}).get("focused") is True))
        and row.get("retention", {}).get("old_witness_seen") is False
        and row.get("retention", {}).get("target_absent_samples") == 0
        and type(row.get("retention", {}).get("capture_count")) is int
        and row["retention"]["capture_count"] >= 2
        and row.get("overlap_refusals") == 0
        and row.get("source_max_active") == 1
        and row.get("stop", {}).get("confirmed") is True) else "observed_failure"


def configure_device(device):
    device.shell("svc", "power", "stayon", "true")
    for key, value in (("window_animation_scale", "0"), ("transition_animation_scale", "0"),
                       ("animator_duration_scale", "1")):
        device.shell("settings", "put", "global", key, value)
    if device.profile == "phone":
        device.shell("wm", "size", "780x1688")
        device.shell("wm", "density", "320")
        device.shell("settings", "put", "system", "accelerometer_rotation", "0")
        device.shell("settings", "put", "system", "user_rotation", "1")
    else:
        device.shell("wm", "size", "1920x1080")
        device.shell("wm", "density", "240")
    device.key("KEYCODE_WAKEUP")
    device.key("KEYCODE_MENU")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    args.out.mkdir(parents=True, exist_ok=True)
    result = {"status": "preparing", "synthetic_only": True, "physical_device": False,
        "scope": "Test9 rapid preview picture qualification only; not a startup series or a before/after benchmark.",
        "requested_bursts": 3, "commands_per_burst": COMMANDS, "rows": [],
        "selection_to_first_image_measured": False, "audio_measured": False,
        "decoder_drop_counters_measured": False, "no_app_instrumentation": True}
    observer = None
    try:
        plan = json.loads(args.plan.read_text())
        candidate = next(item for item in plan["versions"] if item["id"] == "after")
        if (candidate["sha256"] != EXPECTED_SHA or candidate["app_commit"] != EXPECTED_COMMIT
                or candidate["version"] != "0.4.0-emotion-test.9" or candidate["code"] != 13
                or sha256(Path(candidate["apk"])) != EXPECTED_SHA):
            raise QAError("immutable_test9_identity_required")
        result.update(profile=plan["profile"], apk={key: value for key, value in candidate.items() if key != "apk"},
            runtime=plan["emulator_launch_requested"], fixture_display_order=plan.get("fixture_display_order"))
        # Reuse the proven observer/connection helpers, without executing any
        # before/after loop or installing Test7 in this additional job.
        observer = Benchmark.__new__(Benchmark)
        observer.device = device = Device(plan["serial"], plan["profile"])
        observer.out, observer.plan, observer.timeout = args.out, {}, 20
        observer.source = Path(plan["playlist_url_file"])
        observer.stats = Path(plan["server_stats_file"])
        device.evidence_dir = args.out
        result["device"] = {key: device.shell("getprop", prop).strip() for key, prop in
            (("model", "ro.product.model"), ("android", "ro.build.version.release"),
             ("sdk", "ro.build.version.sdk"), ("abi", "ro.product.cpu.abi"))}
        if (result["device"]["sdk"] != ("30" if device.profile == "phone" else "36")
                or result["device"]["abi"] != "x86_64"):
            raise QAError("pinned_android_image_profile_required")
        if observer.state().get("syntheticOnly") is not True:
            raise QAError("synthetic_fixture_required")
        configure_device(device)
        device.stop()
        observer.quiet()
        device.install(Path(candidate["apk"]))
        device.import_source(observer.source)
        result["import_preparation"] = device.import_preparation
        result["import_count"] = device.wait_catalogue_count(observer.state().get("catalogueChannels"))
        if not result["import_count"]["entire_catalogue_count_verified"]:
            raise QAError("full_synthetic_catalogue_not_imported")
        result["preparation_stop"] = stop_and_confirm(observer)
        if not result["preparation_stop"]["confirmed"]:
            raise QAError("preparation_player_not_stopped_no_burst")

        for repetition, (initial, final) in enumerate(BURSTS, 1):
            folder = args.out/("burst-"+str(repetition))
            folder.mkdir()
            observer.out = folder
            row = {"repetition": repetition, "initial_channel": "witness_"+initial,
                "final_channel": "witness_"+final, "status": "not_completed",
                "commands_planned": COMMANDS, "burst_completed": False,
                "control": "D-pad" if device.profile == "tv" else "touch"}
            result["rows"].append(row)
            before = None
            try:
                device.stop()
                observer.quiet()
                device.launch()
                initial_name, final_name = "QA Witness "+initial, "QA Witness "+final
                device.group(ready_channel=initial_name)
                device.choose((device.channel(initial_name),), activate=False)
                row["initial_selection"] = device.selection_state(initial_name)
                if not row["initial_selection"]["verified"]:
                    raise QAError("initial_channel_selection_or_focus_unverified")
                roi = device.preview_box(initial_name)
                row["initial_video"] = observation(observer, roi, initial, "initial-video")
                if row["initial_video"]["status"] != "success":
                    raise QAError("initial_channel_not_observed_moving")
                width, height = Image.open(folder/"initial-video-first.png").size
                row["screen_size"] = {"width": width, "height": height}
                if width <= height:
                    raise QAError("landscape_screen_required_before_burst")
                labels = {key: device.channel("QA Witness "+key) for key in ("A", "B")}
                tree = device.wait((labels[initial],))
                boxes = {key: device.bounds(device.matches(tree, (label,))[0]) for key, label in labels.items()}
                command, sequence = burst_commands(device, boxes, initial, final)
                row["planned_channel_sequence"] = sequence
                before = observer.state()
                row["source_before_burst"] = counters(before)
                began = time.monotonic()
                device.shell("sh", "-c", command, timeout=60)
                duration = time.monotonic()-began
                row.update(burst_completed=True, commands_issued=COMMANDS,
                    burst_elapsed_ms=round(duration*1000, 3),
                    mean_injection_command_ms=round(duration*1000/COMMANDS, 3),
                    injection_limit="Elapsed ADB shell time divided by 19; individual app selections during the burst are not observed.")
                row["source_after_burst"] = counters(observer.state())
                # Read real pixels immediately, before XML queries. The ROI
                # is the same preview surface for equally sized A/B labels.
                row["immediate_video"] = observation(observer, roi, final, "immediate-video")
                row["immediate_selection"] = device.selection_state(final_name)
                row["source_after_immediate"] = counters(observer.state())
                row["retention"] = watch_retention(observer, roi, final, initial, folder)
                row["late_video"] = observation(observer, roi, final, "late-video")
                row["late_selection"] = device.selection_state(final_name)
                raw, _, _ = device.screenshot()
                (folder/"final-state.png").write_bytes(raw)
                row["status"] = "observations_complete"
            except QAError as error:
                row.update(status="not_completed", failure=str(error))
            except Exception as error:
                row.update(status="harness_error", failure=type(error).__name__)
            finally:
                if before is not None:
                    try:
                        after = observer.state()
                        row["source_after_observations"] = counters(after)
                        row["source_opens"] = after["opens"]-before["opens"]
                        row["overlap_refusals"] = after["rejectedOverlap"]-before["rejectedOverlap"]
                        row["source_max_active"] = after["maxActive"]
                    except Exception as error:
                        row["source_stats_failure"] = type(error).__name__
                try:
                    row["stop"] = stop_and_confirm(observer)
                except Exception as error:
                    row["stop"] = {"confirmed": False,
                        "failure": str(error) if isinstance(error, QAError) else type(error).__name__}
                if row["status"] == "observations_complete":
                    row["status"] = verdict(row, device.profile)
                write_json(folder/"result.json", row)
                write_json(args.out/"rapid-video-summary.json", result)
                print(json.dumps({"repetition": repetition, "status": row["status"]}), flush=True)
            if row.get("stop", {}).get("confirmed") is not True:
                raise QAError("previous_burst_player_not_stopped_no_next_burst")
        result["status"] = "pass" if len(result["rows"]) == 3 and all(
            row["status"] == "pass" for row in result["rows"]) else "observed_failure"
    except QAError as error:
        result.update(status="blocked", failure=str(error))
    except Exception as error:
        result.update(status="harness_error", failure=type(error).__name__)
    finally:
        if observer is not None:
            try:
                result["final_stop"] = stop_and_confirm(observer)
            except Exception as error:
                result["final_stop"] = {"confirmed": False,
                    "failure": str(error) if isinstance(error, QAError) else type(error).__name__}
            if result["final_stop"].get("confirmed") is not True:
                result["status"] = "cleanup_failed"
            try:
                result["source_stats_final"] = counters(observer.state())
                if (result["status"] == "pass" and
                        (result["source_stats_final"]["rejectedOverlap"] != 0
                         or result["source_stats_final"]["maxActive"] != 1)):
                    result.update(status="observed_failure", failure="source_connection_limit_violation_observed")
            except Exception as error:
                result.update(status="harness_error", failure="final_source_stats_"+type(error).__name__)
        result["not_executed_bursts"] = 3-len(result["rows"])
        write_json(args.out/"rapid-video-summary.json", result)
        print(json.dumps({"status": result["status"]}), flush=True)
    raise SystemExit(0 if result["status"] == "pass" else 2)


if __name__ == "__main__":
    main()
