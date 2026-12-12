#!/usr/bin/env python3
"""One host-PCM qualification per immutable APK; never physical speaker timing.

Run after image timing/soak. A separate continuous zero-PCM sink input keeps
PulseAudio's clock alive. Calibration must prove pre-command coverage first.
Muted preview is checked separately from the voluntary fullscreen command.
"""

import argparse
import io
import json
import time
from pathlib import Path

from PIL import Image

from audio_probe import AudioCapture, find_tone
from playback_benchmark import Benchmark, FULL, QAError
from witness_server import write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--calibration", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    calibration = json.loads(args.calibration.read_text())
    tone = calibration.get("tone", {})
    if not (tone.get("timing_qualified") is True and tone.get("status") == "tone_detected"
            and calibration.get("wrong_frequency_control", {}).get("status") == "tone_not_detected"):
        write_json(args.out / "audio-summary.json", {"status": "not_measured",
            "reason": "host_capture_calibration_not_qualified", "physical_speaker_audio": False})
        return
    benchmark = None
    reports = []
    try:
        benchmark = Benchmark(json.loads(args.plan.read_text()), args.out)
        device = benchmark.device
        for version in ("before", "after"):
            result = {"version": version, "profile": device.profile, "sample_n": 1,
                "scope": "Host PulseAudio PCM; no physical speaker measurement",
                "origin": "Voluntary fullscreen input command; preview channel selection is muted",
                "status": "not_measured", "performance_gain_claim": False}
            capture = None
            try:
                device.stop()
                benchmark.quiet()
                device.install(Path(benchmark.versions[version]["apk"]))
                device.import_source(benchmark.source)
                benchmark.require_full_catalogue()
                device.choose((device.channel("QA Idle"),), activate=False)
                action = device.selection("QA Witness B")
                raw, _, _ = device.screenshot()
                width, height = Image.open(io.BytesIO(raw)).size
                capture = AudioCapture(args.out / (version+"-host-pcm.nut"), seconds=50)
                time.sleep(1.5)
                preview_origin = time.time_ns()
                action()
                time.sleep(5)
                if device.profile == "tv":
                    full_action = lambda: device.key("KEYCODE_DPAD_CENTER")
                else:
                    tree = device.wait(FULL)
                    node = device.matches(tree, FULL)[0]
                    point = device.center(device.bounds(node))
                    full_action = lambda: device.tap(*point)
                full_origin = time.time_ns()
                full_action()
                result["fullscreen_video"] = benchmark.observe(lambda: None, [0, 0, width, height],
                    "B", version+"-audio-fullscreen", allow_initial=True)
                time.sleep(1)
                result["capture"] = capture.stop()
                if result["capture"]["status"] == "captured":
                    result["preview_pcm"] = find_tone(capture.path, 440, preview_origin, full_origin)
                    result["preview_mute_qualified"] = (
                        result["preview_pcm"].get("post_selection_audio_observed_ms", 0) >= 3000
                        and result["preview_pcm"].get("status") == "tone_not_detected"
                        and result["preview_pcm"].get("within_window_max_rms", 1) < .0001)
                    result["fullscreen_pcm"] = find_tone(capture.path, 440, full_origin)
                    result["status"] = ("captured_qualified" if result["fullscreen_pcm"].get("timing_qualified")
                        and result["fullscreen_pcm"].get("status") == "tone_detected" else "captured_unqualified")
            except QAError as error:
                result.update(status="not_measured", reason=str(error))
            except Exception as error:
                result.update(status="not_measured", reason=type(error).__name__)
            finally:
                if capture is not None and capture.process.poll() is None:
                    capture.stop()
                device.stop()
                reports.append(result)
                write_json(args.out / "audio-summary.json", {"qualifications": reports,
                    "performance_gain_claim": False, "full_audio_benchmark_n20": False})
                print(json.dumps({"audio": version, "status": result["status"]}), flush=True)
    finally:
        if benchmark is not None:
            benchmark.device.stop()


if __name__ == "__main__":
    main()
