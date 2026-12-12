#!/usr/bin/env python3
"""Lecteur indépendant mpv officiel, même AVD et même mire que Emotion."""

import argparse
import io
import json
import os
import re
import statistics
import time
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from playback_benchmark import (Device, MIN_MOTION, QAError, decode_png,
                                motion_fraction, sha256, witness_present)
from witness_server import write_json

MPV = "is.xyz.mpv"
EXPECTED = "347cef5d0c2fe76ec95e19685597ad5d208e5309cc0642d51ae656b125ce1d07"


def reference_intent(media, software=False):
    # mpv's public ACTION_VIEW contract uses a Byte, not the Int emitted by
    # `am start --ei`. Android's Intent URI parser preserves b.decode_mode.
    # Keep the data URL byte-for-byte identical for both decoding modes.
    source = urlsplit(media)
    if source.scheme != "http" or source.hostname not in ("127.0.0.1", "localhost"):
        raise QAError("local_synthetic_source_required")
    if source.username or source.password or not source.port or source.fragment:
        raise QAError("invalid_local_synthetic_source")
    if not software:
        return ["am", "start", "-W", "-n", MPV+"/.MPVActivity", "-a",
                "android.intent.action.VIEW", "-d", media, "-t", "video/mp2t"]
    return ["am", "start", "-W", "intent:"+media.split(":", 1)[1]+
            "#Intent;scheme=http;action=android.intent.action.VIEW;"
            "type=video/mp2t;component=is.xyz.mpv/.MPVActivity;b.decode_mode=2;end"]


def launch_diagnostics(output):
    # `am start` echoes its data URI. Export only a fixed schema, never output.
    status = re.search(r"(?m)^Status:\s*(ok|timeout|error)\s*$", output)
    result = {"status": status.group(1) if status else "unreported",
              "reference_activity_reported": bool(re.search(
                  r"(?m)^Activity:\s*is\.xyz\.mpv/(?:\.|is\.xyz\.mpv\.)?MPVActivity\s*$", output)),
              "launch_error_reported": bool(re.search(r"(?im)^Error:", output))}
    for field in ("ThisTime", "TotalTime", "WaitTime"):
        match = re.search(r"(?m)^"+field+r":\s*(\d+)\s*$", output)
        result[field+"_ms"] = int(match.group(1)) if match else None
    return result


def engine_diagnostics(output):
    # Only the official mpv tag is read, and only counters/known enum values
    # leave memory. Logcat may contain data/redirect URIs: do NOT save it.
    rows = output.splitlines()
    signals = {
        "surface_attach": r"\battaching surface\b",
        "surface_detach": r"\bdetaching surface\b",
        "start_file": r"\bevent:\s*start-file\b",
        "file_loaded": r"\bevent:\s*file-loaded\b",
        "playback_restart": r"\bevent:\s*playback-restart\b",
        "end_file": r"\bevent:\s*end-file\b",
        "shutdown": r"\bevent:\s*shutdown\b",
        "video_track": r"\(\+\)\s+Video\b",
        "audio_track": r"\(\+\)\s+Audio\b",
        "video_output": r"\bVO:\s*\[",
        "audio_output": r"\bAO:\s*\[",
        "hardware_decode_reported": r"\bUsing hardware decoding\b",
        "software_decode_reported": r"\bUsing software decoding\b",
    }
    result = {name: sum(bool(re.search(pattern, row, re.I)) for row in rows)
              for name, pattern in signals.items()}
    error_words = r"\b(error|failed|failure|unsupported|fatal|timed out|refused)\b"
    for name, words in {
        "decoder_error": r"\b(decoder|decoding|mediacodec|hwdec)\b",
        "surface_error": r"\b(surface|egl|opengl|gpu)\b",
        "network_error": r"\b(http|https|tls|connection|network)\b",
        "demuxer_error": r"\b(demux|demuxer|lavf)\b",
        "audio_error": r"\b(audio|audiotrack|opensles)\b",
    }.items():
        result[name] = sum(bool(re.search(words, row, re.I) and re.search(error_words, row, re.I))
                           for row in rows)
    result["log_rows"] = len(rows)
    result["tail_may_be_truncated"] = len(rows) >= 1500
    result["video_codecs_reported"] = sorted({codec.lower()
        for row in rows if re.search(r"\(\+\)\s+Video\b", row)
        for codec in re.findall(r"\b(h264|hevc|mpeg2video|vp8|vp9|av1)\b", row, re.I)})
    result["audio_codecs_reported"] = sorted({codec.lower()
        for row in rows if re.search(r"\(\+\)\s+Audio\b", row)
        for codec in re.findall(r"\b(aac|mp3|ac3|eac3|opus|vorbis)\b", row, re.I)})
    # Events and tracks diagnose the engine. None is first-image evidence.
    result["first_image_evidence"] = False
    return result


def display_diagnostics(device):
    result = {}
    for key in ("accelerometer_rotation", "user_rotation"):
        value = device.shell("settings", "get", "system", key, check=False, timeout=5).strip()
        result[key] = int(value) if re.fullmatch(r"[0-3]", value) else None
    window = device.shell("dumpsys", "window", "displays", check=False, timeout=5)
    rotations = re.findall(r"\bmRotation=(?:ROTATION_)?(0|1|2|3|90|180|270)\b", window)
    result["display_rotation_reported"] = sorted({int(value) for value in rotations})
    activity = device.shell("dumpsys", "activity", "activities", check=False, timeout=5)
    result["reference_resumed"] = any("is.xyz.mpv/" in line and
        ("ResumedActivity" in line or "mResumedActivity" in line)
        for line in activity.splitlines())
    power = device.shell("dumpsys", "power", check=False, timeout=5)
    awake = re.search(r"\bmWakefulness=(Awake|Asleep|Dozing|Dreaming)\b", power)
    result["wakefulness"] = awake.group(1) if awake else "unreported"
    return result


def optional_display_diagnostics(device):
    try:
        return display_diagnostics(device)
    except QAError as error:
        return {"diagnostic_failure": str(error)}


def wait_released(stats_file, seconds=8):
    deadline = time.monotonic()+seconds
    while time.monotonic() < deadline:
        if json.loads(stats_file.read_text())["active"] == 0:
            return True
        time.sleep(.1)
    return False


def observe_reference(device, out, action, prefix, timeout=30):
    # A fullscreen reference may rotate after discovering video dimensions.
    # Its ROI must use the CURRENT screenshot, not the portrait launcher size.
    # Reuse the exact fixture/motion predicates used for the Emotion APKs.
    def frame(raw):
        size = Image.open(io.BytesIO(raw)).size
        return decode_png(raw, [0, 0, *size]), size

    raw, _, _ = device.screenshot()
    initial, previous_size = frame(raw)
    if witness_present(initial, "B")[0]:
        raise QAError("target_picture_present_before_selection")
    origin = time.monotonic_ns()
    action()
    injection_end = time.monotonic_ns()
    previous_nonmatch, candidate, captures, changes = 0.0, None, [], []
    while time.monotonic() < origin/1e9+timeout:
        raw, start, finish = device.screenshot()
        decoded, size = frame(raw)
        start_ms, end_ms = (start-origin)/1e6, (finish-origin)/1e6
        if size != previous_size:
            # A resize itself cannot validate motion of a static picture.
            candidate = None
            previous_size = size
            changes.append({"at_ms": round(start_ms, 3), "width": size[0], "height": size[1]})
        good, distance = witness_present(decoded, "B")
        captures.append({"start_ms": round(start_ms, 3), "end_ms": round(end_ms, 3),
                         "witness": good, "color_distance": distance,
                         "width": size[0], "height": size[1]})
        if good:
            if candidate is None:
                candidate = decoded, raw, start_ms, end_ms, previous_nonmatch
            elif motion_fraction(candidate[0], decoded) >= MIN_MOTION:
                (out/(prefix+"-first.png")).write_bytes(candidate[1])
                (out/(prefix+"-moving.png")).write_bytes(raw)
                write_json(out/(prefix+"-observations.json"), captures)
                return {"status": "success", "ttff_observed_upper_ms": round(candidate[3], 3),
                        "timing_origin": "reference_launch_command",
                        "last_no_frame_capture_start_ms": round(candidate[4], 3),
                        "observation_interval_width_ms": round(candidate[3]-candidate[4], 3),
                        "motion_confirmed_ms": round(end_ms, 3),
                        "input_command_ms": round((injection_end-origin)/1e6, 3),
                        "capture_count": len(captures), "screen_size": list(size),
                        "screen_size_changes": changes,
                        "capture_median_ms": statistics.median(x["end_ms"]-x["start_ms"] for x in captures),
                        "audio_first_ms": None, "failure": None}
        else:
            previous_nonmatch, candidate = start_ms, None
        time.sleep(.08)
    write_json(out/(prefix+"-observations.json"), captures)
    return {"status": "timeout", "ttff_observed_upper_ms": None,
            "timing_origin": "reference_launch_command", "capture_count": len(captures),
            "last_no_frame_capture_start_ms": round(previous_nonmatch, 3),
            "motion_confirmed_ms": None, "audio_first_ms": None,
            "screen_size": list(previous_size), "screen_size_changes": changes,
            "input_command_ms": round((injection_end-origin)/1e6, 3),
            "timeout_seconds": timeout, "failure": "no_verified_moving_witness_before_deadline"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--profile", choices=["phone", "tv"], required=True)
    parser.add_argument("--source-file", type=Path, required=True)
    parser.add_argument("--stats-file", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    args.out.mkdir(parents=True, exist_ok=True)
    result = {"profile": args.profile, "reference": "mpv-android 2026-09-17-release",
              "synthetic_only": True, "same_fixture_channel": "witness_B",
              "sha256": sha256(args.apk), "stage": "hash_check", "audio_first_ms": None,
              "attempts": [], "raw_engine_logs_saved": False}
    device = None
    try:
        if result["sha256"] != EXPECTED:
            raise QAError("official_reference_digest_mismatch")
        source = urlsplit(args.source_file.read_text().strip())
        if source.scheme != "http" or source.hostname not in ("127.0.0.1", "localhost"):
            raise QAError("local_synthetic_source_required")
        media = f"{source.scheme}://{source.netloc}/live/qa/qa/2.ts"
        reference_intent(media)  # Validate even before any device command.
        device = Device(args.serial, args.profile)
        device.stop()
        device.shell("am", "force-stop", MPV, check=False)
        if not wait_released(args.stats_file):
            raise QAError("previous_stream_not_released")
        result["stage"] = "installing_official_reference"
        write_json(args.out / "reference-progress.json", result)
        output = device.adb("install", "--no-streaming", "-r", str(args.apk), timeout=180)
        if b"Success" not in output:
            raise QAError("reference_install_failed")
        device.adb("reverse", f"tcp:{source.port}", f"tcp:{source.port}")
        device.shell("input", "keyevent", "KEYCODE_WAKEUP")
        if args.profile == "phone":
            # Same system rotation settings as both Emotion qualifications.
            device.shell("settings", "put", "system", "accelerometer_rotation", "0")
            device.shell("settings", "put", "system", "user_rotation", "1")
        result["stage"] = "playing_same_synthetic_url"
        write_json(args.out / "reference-progress.json", result)
        stats_before = json.loads(args.stats_file.read_text())
        # Preserve default-mode failure. On a phone only, one explicitly
        # labelled software-decoding attempt can qualify a compatible reader.
        # This is not a diagnosis of a hardware-decoder defect and changes no
        # settings in either Emotion APK or in the fixture/network.
        modes = (False, True) if args.profile == "phone" else (False,)
        for software in modes:
            device.shell("am", "force-stop", MPV, check=False)
            if not wait_released(args.stats_file):
                raise QAError("previous_reference_stream_not_released")
            prefix = "reference-software-video" if software else "reference-video"
            attempt = {"mode": "software_requested" if software else "default",
                       "display_before": optional_display_diagnostics(device)}
            result["attempts"].append(attempt)
            before = json.loads(args.stats_file.read_text())
            # The disposable emulator contains synthetic sources only. Clear
            # the buffer to separate attempts; logcat is read after timing.
            device.adb("logcat", "-b", "main", "-c", timeout=5, check=False)

            def action():
                launch = device.shell(*reference_intent(media, software))
                attempt["launch"] = launch_diagnostics(launch)
                if attempt["launch"]["launch_error_reported"] or attempt["launch"]["status"] == "error":
                    raise QAError("reference_activity_launch_failed")

            try:
                attempt["video"] = observe_reference(device, args.out, action, prefix)
            except QAError as error:
                attempt["video"] = {"status": "blocked", "failure": str(error)}
            raw, _, _ = device.screenshot()
            (args.out/(prefix+"-final-screen.png")).write_bytes(raw)
            (args.out/"reference-final-screen.png").write_bytes(raw)
            attempt["display_after"] = optional_display_diagnostics(device)
            try:
                logs = device.adb("logcat", "-b", "main", "-d", "-t", "1500", "-v", "brief",
                                  "mpv:V", "*:S", timeout=5, check=False).decode(errors="replace")
                attempt["engine"] = engine_diagnostics(logs)
                del logs
            except QAError as error:
                attempt["diagnostic_failure"] = str(error)
            after = json.loads(args.stats_file.read_text())
            attempt["source_opens"] = after["opens"]-before["opens"]
            attempt["overlap_refusals"] = after["rejectedOverlap"]-before["rejectedOverlap"]
            result["video"] = attempt["video"]
            result["qualified_mode"] = attempt["mode"] if attempt["video"]["status"] == "success" else None
            write_json(args.out/"reference-progress.json", result)
            if attempt["video"]["status"] != "timeout":
                break
        stats_after = json.loads(args.stats_file.read_text())
        result.update(status="completed", stage="completed",
                      source_opens=stats_after["opens"]-stats_before["opens"],
                      overlap_refusals=stats_after["rejectedOverlap"]-stats_before["rejectedOverlap"])
    except QAError as error:
        result.update(status="blocked", failure=str(error))
    except Exception as error:
        result.update(status="harness_error", failure=type(error).__name__)
    finally:
        if device is not None:
            try:
                device.shell("am", "force-stop", MPV, check=False)
                released = wait_released(args.stats_file)
                result["stream_released_after_reference"] = released
                if not released:
                    result.update(status="blocked", failure="reference_stream_not_released")
                    if "video" in result:
                        result["video"] = dict(result["video"],
                            observed_video_status=result["video"]["status"], status="cleanup_failed")
            except Exception as error:
                result.update(status="blocked", failure=str(error) if isinstance(error, QAError)
                              else "reference_cleanup_"+type(error).__name__)
                if "video" in result:
                    result["video"] = dict(result["video"],
                        observed_video_status=result["video"]["status"], status="cleanup_failed")
        write_json(args.out / "reference-result.json", result)
        print(json.dumps({"reference": result.get("status"), "stage": result["stage"],
                          "video_status": result.get("video", {}).get("status"), "failure": result.get("failure")}), flush=True)


if __name__ == "__main__":
    main()
