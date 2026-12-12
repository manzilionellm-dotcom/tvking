#!/usr/bin/env python3
"""Android-to-host audio positive control, then two immutable APKs in series.

No provider input is accepted. Raw dumpsys/pactl text is parsed in memory
and never written. One observation per APK; no n=20 or gain claim.
"""

import argparse
import io
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

SHARED = Path(__file__).resolve().parents[1]/"emotion_live_benchmark"
sys.path.insert(0, str(SHARED))

from PIL import Image
from audio_probe import AudioCapture, SERVER, find_tone
from playback_benchmark import Benchmark, Device, FULL, PACKAGE, QAError, sha256
from qualify_reference import EXPECTED as MPV_SHA, MPV, observe_reference, reference_intent
from witness_server import write_json

EXPECTED = {
    "before": ("6a2b73677762cec43e97325cfb2bbe4360aeeaa58c0a05202a6a500719131208", "441e53b37a3d7ba71e26f814af13c2bb584003e5"),
    "after": ("de6c7ee4ef7d340e6ec255281e38f943bb38fc36a2f1dfd25d2d402e0102dd4b", "009ca4098ef934e8729afa4f97b8fa02772faa99"),
}


def command(argv, timeout=8):
    try:
        result = subprocess.run(argv, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise QAError("audio_control_command_timeout") from None
    if result.returncode:
        raise QAError("audio_control_command_failed")
    return result.stdout.decode(errors="replace")


def volume_query(text):
    match = re.search(r"volume is (\d+) in range \[(\d+)\.\.(\d+)\]", text)
    return {"index": int(match[1]), "min": int(match[2]), "max": int(match[3])} if match else {
        "index": None, "min": None, "max": None}


def android_view(volume_text, dump, target_uid):
    result = {"music_volume": volume_query(volume_text), "music_muted": None,
              "music_muted_internally": None, "music_current_device_indices": [],
              "fixed_volume": None, "target_audiotrack_configurations": None,
              "target_audiotrack_started": None}
    block = re.search(r"(?ms)^\s*-\s*STREAM_MUSIC\b.*?(?=^\s*-\s*STREAM_\w+|\Z)", dump)
    if block:
        for key, label in (("music_muted", "Muted"), ("music_muted_internally", "Muted Internally")):
            match = re.search(r"(?im)^\s*"+label+r":\s*(true|false)\b", block[0])
            result[key] = match[1].lower() == "true" if match else None
        current = re.search(r"(?m)^\s*Current:\s*(.*)$", block[0])
        if current:
            result["music_current_device_indices"] = [{"device_type_hex": m[0].lower(), "index": int(m[1])}
                for m in re.findall(r"\b([0-9a-fA-F]{1,8})\s*\([^)]*\):\s*(\d+)", current[1])]
    fixed = re.search(r"\bmUseFixedVolume[=:]\s*(true|false)\b", dump)
    result["fixed_volume"] = fixed[1] == "true" if fixed else None
    # API30 and API36 expose u/pid, not uid/pid. Ignore all attributes/tags.
    rows = [line for line in dump.splitlines() if "AudioPlaybackConfiguration" in line
            and "type:android.media.AudioTrack" in line]
    matching = []
    for line in rows:
        uid = re.search(r"\bu/pid:(\d+)/(\d+)", line)
        if uid and target_uid is not None and int(uid[1]) == target_uid:
            matching.append(line)
    if matching:
        result["target_audiotrack_configurations"] = len(matching)
        result["target_audiotrack_started"] = sum(bool(re.search(r"\bstate:started\b", line)) for line in matching)
    return result


def android_state(device, package):
    uid_text = device.shell("cmd", "package", "list", "packages", "-U", package, timeout=5, check=False)
    uid = re.search(r"\buid:(\d+)\b", uid_text)
    volume = device.shell("cmd", "media_session", "volume", "--stream", "3", "--get", timeout=5, check=False)
    dump = device.shell("dumpsys", "audio", timeout=5, check=False)
    return android_view(volume, dump, int(uid[1]) if uid else None)


def client_kind(client):
    props = client.get("properties") or {}
    text = " ".join(str(props.get(key, "")) for key in ("application.process.binary", "application.name")).lower()
    if re.search(r"qemu|emulator", text):
        return "emulator"
    for token, label in (("pacat", "silence_primer"), ("paplay", "host_calibration"), ("ffmpeg", "capture")):
        if token in text:
            return label
    return "other"


def pulse_raw():
    return {name: json.loads(command(["pactl", "--server="+SERVER, "--format=json", "list", name]))
            for name in ("sinks", "clients", "sink-inputs")}


def channel_volumes(item):
    return [int(value["value"]) for value in (item.get("volume") or {}).values()
            if isinstance(value, dict) and type(value.get("value")) is int]


def pulse_view(raw):
    clients = {str(item.get("index")): client_kind(item) for item in raw["clients"]}
    sinks = {str(item.get("index")): item.get("name") == "emotion_qa" for item in raw["sinks"]}
    target = [item for item in raw["sinks"] if item.get("name") == "emotion_qa"]
    inputs = [{"client_kind": clients.get(str(item.get("client")), "unidentified"),
        "target_sink": sinks.get(str(item.get("sink"))),
        "mute": item.get("mute") if type(item.get("mute")) is bool else None,
        "corked": item.get("corked") if type(item.get("corked")) is bool else None,
        "channel_volume_values": channel_volumes(item)} for item in raw["sink-inputs"]]
    target_view = None if len(target) != 1 else {"mute": target[0].get("mute"),
        "channel_volume_values": channel_volumes(target[0])}
    emulator = [item for item in inputs if item["client_kind"] == "emulator"]
    verified = bool(target_view and target_view["mute"] is False
        and target_view["channel_volume_values"] and all(value == 65536 for value in target_view["channel_volume_values"])
        and emulator and all(item["target_sink"] is True and item["mute"] is False
            and item["channel_volume_values"] and all(value == 65536 for value in item["channel_volume_values"])
            for item in emulator))
    return {"client_counts": {label: sum(kind == label for kind in clients.values())
            for label in ("emulator", "silence_primer", "host_calibration", "capture", "other")},
        "target_sink": target_view, "sink_inputs": inputs, "emulator_inputs": len(emulator),
        "routing_and_volume_verified": verified}


def snapshot(device, package):
    result = {}
    for key, collect in (("android", lambda: android_state(device, package)), ("pulse", lambda: pulse_view(pulse_raw()))):
        try:
            result[key] = collect()
        except Exception as error:
            result[key] = {"diagnostic_failure": str(error) if isinstance(error, QAError) else type(error).__name__}
    return result


def normalize_guest(device, package, target):
    before = android_state(device, package)
    device.shell("cmd", "media_session", "volume", "--stream", "3", "--set", str(target), "--get", timeout=5)
    after = android_state(device, package)
    verified = guest_controls_verified(after, target)
    return {"before": before, "requested_music_index": target, "after": after, "verified": verified}


def guest_controls_verified(state, target):
    return (state.get("music_volume", {}).get("index") == target
            and state.get("music_muted") is False
            and state.get("music_muted_internally") is False)


def normalize_pulse():
    raw = pulse_raw()
    before = pulse_view(raw)
    target = [item for item in raw["sinks"] if item.get("name") == "emotion_qa"]
    if len(target) != 1:
        raise QAError("owned_audio_sink_missing_or_ambiguous")
    target_index = str(target[0].get("index"))
    command(["pactl", "--server="+SERVER, "set-sink-mute", "emotion_qa", "0"])
    command(["pactl", "--server="+SERVER, "set-sink-volume", "emotion_qa", "100%"])
    emulator_clients = {str(item["index"]) for item in raw["clients"] if client_kind(item) == "emulator"}
    adjusted = 0
    for item in raw["sink-inputs"]:
        if str(item.get("client")) not in emulator_clients or type(item.get("index")) is not int:
            continue
        index = str(item["index"])
        if str(item.get("sink")) != target_index:
            command(["pactl", "--server="+SERVER, "move-sink-input", index, "emotion_qa"])
        command(["pactl", "--server="+SERVER, "set-sink-input-mute", index, "0"])
        command(["pactl", "--server="+SERVER, "set-sink-input-volume", index, "100%"])
        adjusted += 1
    return {"before": before, "emulator_inputs_adjusted": adjusted, "after": pulse_view(pulse_raw())}


def stop_all(observer):
    observer.device.stop()
    observer.device.shell("am", "force-stop", MPV, check=False)
    observer.quiet(timeout=8)
    state = observer.state()
    opens = state.get("opens")
    end = time.monotonic()+1
    while time.monotonic() < end:
        state = observer.state()
        if state.get("active") != 0 or state.get("opens") != opens:
            raise QAError("previous_audio_player_stream_not_released")
        time.sleep(.1)
    return {"active": state.get("active"), "opens": state.get("opens"),
            "rejectedOverlap": state.get("rejectedOverlap"), "zero_active_stable_seconds": 1,
            "confirmed": True}


def mute_verdict(android_positive, fullscreen_positive, preview_video, preview_pcm):
    if not android_positive or not fullscreen_positive or preview_video.get("status") != "success":
        return {"qualified": False, "status": "unqualified_positive_control_or_playing_preview_missing"}
    duration = preview_pcm.get("post_selection_audio_observed_ms")
    rms = preview_pcm.get("within_window_max_rms")
    if not isinstance(duration, (int, float)) or duration < 3000 or not isinstance(rms, (int, float)):
        return {"qualified": False, "status": "unqualified_capture_coverage"}
    quiet = preview_pcm.get("status") == "tone_not_detected" and rms < .0001
    return {"qualified": quiet, "status": "silence_observed_with_positive_controls" if quiet else "audio_observed_in_preview"}


def configure(device):
    device.shell("svc", "power", "stayon", "true")
    for key, value in (("window_animation_scale", "0"), ("transition_animation_scale", "0"), ("animator_duration_scale", "1")):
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
    for name in ("plan", "reference-apk", "calibration", "out"):
        parser.add_argument("--"+name, required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    result = {"status": "preparing", "synthetic_only": True, "physical_speaker_audio": False,
        "sample_n_per_apk": 1, "performance_gain_claim": False, "full_audio_benchmark_n20": False,
        "qualifications": [], "raw_diagnostics_saved": False, "android_to_host_pcm_qualified": False}
    observer = None
    capture = None
    try:
        calibration = json.loads(args.calibration.read_text())
        if not (calibration.get("tone", {}).get("status") == "tone_detected"
                and calibration["tone"].get("timing_qualified") is True
                and calibration.get("wrong_frequency_control", {}).get("status") == "tone_not_detected"):
            raise QAError("host_capture_calibration_not_qualified")
        plan = json.loads(args.plan.read_text())
        apps = {item["id"]: item for item in plan["versions"]}
        for version, (digest, commit) in EXPECTED.items():
            if (apps[version]["sha256"] != digest or apps[version]["app_commit"] != commit
                    or sha256(Path(apps[version]["apk"])) != digest):
                raise QAError("immutable_apk_identity_required")
        if sha256(args.reference_apk) != MPV_SHA:
            raise QAError("immutable_reference_identity_required")
        result.update(profile=plan["profile"], runtime=plan["emulator_launch_requested"],
            versions=[{k: v for k, v in app.items() if k != "apk"} for app in apps.values()])
        observer = Benchmark.__new__(Benchmark)
        observer.device = device = Device(plan["serial"], plan["profile"])
        observer.source, observer.stats = Path(plan["playlist_url_file"]), Path(plan["server_stats_file"])
        observer.out, observer.plan, observer.timeout = args.out, {}, 20
        device.evidence_dir = args.out
        if observer.state().get("syntheticOnly") is not True:
            raise QAError("synthetic_fixture_required")
        address = urlsplit(observer.source.read_text().strip())
        media = f"{address.scheme}://{address.netloc}/live/qa/qa/2.ts"
        reference_intent(media, True)  # Rejects non-local source/authority.
        probe = json.loads(command(["ffprobe", "-v", "error", "-show_entries",
            "stream=codec_type,codec_name,sample_rate,channels", "-of", "json", str(observer.source.parent/"B.mp4")]))
        audio = [stream for stream in probe.get("streams", []) if stream.get("codec_type") == "audio"]
        if len(audio) != 1 or audio[0].get("codec_name") != "aac" or audio[0].get("sample_rate") != "48000":
            raise QAError("generated_aac_fixture_not_verified")
        result["fixture_audio"] = {key: audio[0].get(key) for key in ("codec_name", "sample_rate", "channels")}
        configure(device)
        stop_all(observer)
        result["initial_controls_before_any_volume_adjustment"] = snapshot(device, MPV)
        initial = result["initial_controls_before_any_volume_adjustment"].get("android", {}).get("music_volume", {})
        target = initial.get("max")
        if type(target) is not int or not 1 <= target <= 100:
            raise QAError("stream_music_volume_range_unavailable")
        result["explicit_music_index_for_both_apks"] = target
        result["control_policy"] = "Fresh disposable AVD only: STREAM_MUSIC maximum, host sink and emulator inputs 100%, unmuted; identical settings for both APKs. Initial state retained; AVD destroyed after qualification."
        reference = result["android_control"] = {"player": "mpv official pinned APK", "mode": "software_requested",
            "scope": "Steady positive control from Android, not a first-sound latency measurement"}
        installed = device.adb("install", "--no-streaming", "-r", str(args.reference_apk), timeout=180)
        if b"Success" not in installed:
            raise QAError("reference_install_failed")
        device.adb("reverse", f"tcp:{address.port}", f"tcp:{address.port}")
        reference["guest_controls"] = normalize_guest(device, MPV, target)
        reference["host_controls_before_play"] = normalize_pulse()
        reference["video"] = observe_reference(device, args.out,
            lambda: device.shell(*reference_intent(media, True)), "android-positive-video", timeout=20)
        if reference["video"]["status"] != "success":
            raise QAError("android_positive_video_not_qualified")
        reference["host_controls_while_playing"] = normalize_pulse()
        capture = AudioCapture(args.out/"android-positive-host-pcm.nut", seconds=30)
        time.sleep(6)
        reference["active_diagnostics"] = snapshot(device, MPV)
        reference["capture"] = capture.stop()
        reference["pcm"] = find_tone(capture.path, 440)
        reference["wrong_frequency_control"] = find_tone(capture.path, 330)
        result["android_to_host_pcm_qualified"] = (
            reference["pcm"].get("status") == "tone_detected"
            and reference["wrong_frequency_control"].get("status") == "tone_not_detected"
            and reference["guest_controls"]["verified"]
            and guest_controls_verified(reference["active_diagnostics"].get("android", {}), target)
            and reference["active_diagnostics"].get("pulse", {}).get("routing_and_volume_verified") is True)
        reference["stop"] = stop_all(observer)
        if reference["stop"].get("confirmed") is not True:
            raise QAError("reference_stream_not_released_no_apk_trials")
        write_json(args.out/"audio-path-summary.json", result)
        if not result["android_to_host_pcm_qualified"]:
            raise QAError("android_to_host_pcm_unqualified_apk_trials_not_executed")

        for version in ("before", "after"):
            row = {"version": version, "sample_n": 1, "status": "not_completed"}
            result["qualifications"].append(row)
            try:
                stop_all(observer)
                device.install(Path(apps[version]["apk"]))
                device.import_source(observer.source)
                row["import_preparation"] = device.import_preparation
                observer.require_full_catalogue()
                device.choose((device.channel("QA Idle"),), activate=False)
                row["controls_before_adjustment"] = snapshot(device, PACKAGE)
                row["guest_controls"] = normalize_guest(device, PACKAGE, target)
                row["host_controls"] = normalize_pulse()
                if not row["guest_controls"]["verified"]:
                    raise QAError("explicit_guest_volume_not_verified")
                roi = device.preview_box("QA Idle")
                action = device.selection("QA Witness B")
                raw, _, _ = device.screenshot()
                width, height = Image.open(io.BytesIO(raw)).size
                capture = AudioCapture(args.out/(version+"-host-pcm.nut"), seconds=60)
                time.sleep(1.5)
                preview_origin = time.time_ns()
                action()
                observer.timeout = 8
                row["preview_video"] = observer.observe(lambda: None, roi, "B", version+"-preview-video", allow_initial=True)
                while (time.time_ns()-preview_origin)/1e9 < 5:
                    time.sleep(.1)
                row["preview_selection"] = device.selection_state("QA Witness B")
                if device.profile == "tv":
                    full_action = lambda: device.key("KEYCODE_DPAD_CENTER")
                else:
                    tree = device.wait(FULL)
                    point = device.center(device.bounds(device.matches(tree, FULL)[0]))
                    full_action = lambda: device.tap(*point)
                full_origin = time.time_ns()
                full_action()
                observer.timeout = 20
                row["fullscreen_video"] = observer.observe(lambda: None, [0, 0, width, height], "B", version+"-fullscreen-video", allow_initial=True)
                time.sleep(2)
                row["fullscreen_diagnostics"] = snapshot(device, PACKAGE)
                row["capture"] = capture.stop()
                row["preview_pcm"] = find_tone(capture.path, 440, preview_origin, full_origin)
                row["fullscreen_pcm"] = find_tone(capture.path, 440, full_origin)
                row["controls_observed_fullscreen"] = (
                    guest_controls_verified(row["fullscreen_diagnostics"].get("android", {}), target)
                    and row["fullscreen_diagnostics"].get("pulse", {}).get("routing_and_volume_verified") is True)
                row["fullscreen_audio_qualified"] = (row["fullscreen_video"].get("status") == "success"
                    and row["fullscreen_pcm"].get("status") == "tone_detected"
                    and row["controls_observed_fullscreen"] and row["preview_selection"]["verified"])
                row["first_sound_timing_qualified"] = (row["fullscreen_audio_qualified"]
                    and row["fullscreen_pcm"].get("timing_qualified") is True)
                row["preview_mute"] = mute_verdict(True, row["fullscreen_audio_qualified"], row["preview_video"], row["preview_pcm"])
                row["status"] = "audio_present_qualified" if row["fullscreen_audio_qualified"] else "audio_not_qualified"
            except QAError as error:
                row.update(status="not_completed", failure=str(error))
            except Exception as error:
                row.update(status="harness_error", failure=type(error).__name__)
            finally:
                if capture is not None and capture.process.poll() is None:
                    capture.stop()
                try:
                    row["stop"] = stop_all(observer)
                except Exception as error:
                    row["stop"] = {"confirmed": False, "failure": str(error) if isinstance(error, QAError) else type(error).__name__}
                write_json(args.out/"audio-path-summary.json", result)
                print(json.dumps({"audio": version, "status": row["status"]}), flush=True)
            if row.get("stop", {}).get("confirmed") is not True:
                raise QAError("previous_apk_stream_not_released_no_next_apk")
        rows = result["qualifications"]
        result["status"] = "pass" if (len(rows) == 2 and all(row.get("fullscreen_audio_qualified") is True for row in rows)
            and rows[1].get("preview_mute", {}).get("qualified") is True) else "observed_failure"
    except QAError as error:
        result.update(status="blocked", failure=str(error))
    except Exception as error:
        result.update(status="harness_error", failure=type(error).__name__)
    finally:
        if capture is not None and capture.process.poll() is None:
            capture.stop()
        if observer is not None:
            try:
                result["final_stop"] = stop_all(observer)
                if result["final_stop"].get("confirmed") is not True:
                    result.update(status="cleanup_failed", failure="final_audio_stream_release_unverified")
                stats = observer.state()
                result["source_counters"] = {key: stats.get(key) for key in ("active", "maxActive", "opens", "rejectedOverlap")}
                if stats.get("rejectedOverlap") != 0 and result["status"] == "pass":
                    result.update(status="observed_failure", failure="source_overlap_refusal_observed")
            except Exception as error:
                result.update(status="cleanup_failed", failure=str(error) if isinstance(error, QAError) else type(error).__name__)
        result["not_executed_apk_trials"] = 2-len(result["qualifications"])
        write_json(args.out/"audio-path-summary.json", result)
        print(json.dumps({"audio": "completed", "status": result["status"]}), flush=True)
    raise SystemExit(0 if result["status"] == "pass" else 2)


if __name__ == "__main__":
    main()
