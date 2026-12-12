#!/usr/bin/env python3
"""One visible B -> fullscreen A -> returned A journey per immutable APK."""

import argparse
import io
import json
import time
from pathlib import Path

from PIL import Image

from playback_benchmark import Benchmark, FULL, QAError
from witness_server import write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    benchmark = None
    results = []
    try:
        benchmark = Benchmark(json.loads(args.plan.read_text()), args.out)
        device = benchmark.device
        for version in ("before", "after"):
            result = {"version": version, "profile": device.profile, "attempts": 1,
                "scope": "Synthetic B fullscreen zap to A, then back to the currently played A",
                "status": "not_completed"}
            try:
                device.stop()
                benchmark.quiet()
                device.install(Path(benchmark.versions[version]["apk"]))
                device.import_source(benchmark.source)
                benchmark.require_full_catalogue()
                device.choose((device.channel("QA Witness B"),), activate=False)
                if device.profile == "tv":
                    device.key("KEYCODE_DPAD_CENTER")
                else:
                    device.choose(FULL)
                raw, _, _ = device.screenshot()
                width, height = Image.open(io.BytesIO(raw)).size
                roi = [0, 0, width, height]
                result["fullscreen_B"] = benchmark.observe(lambda: None, roi, "B",
                    version+"-fullscreen-B", allow_initial=True)
                if result["fullscreen_B"]["status"] != "success":
                    raise QAError("fullscreen_B_not_playing")
                # The CI fixture order is Idle, B, A. Phone's vertical page
                # swipe and TV's hidden-overlay Down both select the next A.
                # A verified moving A is required: key delivery is no proof.
                time.sleep(7)
                if device.profile == "tv":
                    action = lambda: device.key("KEYCODE_DPAD_DOWN")
                else:
                    action = lambda: device.shell("input", "swipe", str(width//2), str(int(height*.78)),
                        str(width//2), str(int(height*.25)), "300")
                result["fullscreen_A"] = benchmark.observe(action, roi, "A", version+"-fullscreen-A")
                if result["fullscreen_A"]["status"] != "success":
                    raise QAError("fullscreen_zap_A_not_playing")
                device.key("KEYCODE_BACK")
                label = device.channel("QA Witness A")
                tree = device.wait((label,))
                node = device.matches(tree, (label,))[0]
                result["returned_to_current_A_selected"] = node.get("selected") == "true"
                result["returned_to_current_A_focused"] = node.get("focused") == "true" if device.profile == "tv" else None
                raw, _, _ = device.screenshot()
                (args.out / (version+"-returned-channel.png")).write_bytes(raw)
                if result["returned_to_current_A_selected"]:
                    preview_roi = device.preview_box("QA Witness A")
                    result["returned_A_preview"] = benchmark.observe(lambda: None, preview_roi, "A",
                        version+"-returned-A", allow_initial=True)
                result["status"] = ("pass" if result["returned_to_current_A_selected"]
                    and result.get("returned_A_preview", {}).get("status") == "success"
                    and (device.profile != "tv" or result["returned_to_current_A_focused"])
                    else "observed_failure")
            except QAError as error:
                result.update(status="not_completed", reason=str(error))
            except Exception as error:
                result.update(status="harness_error", reason=type(error).__name__)
            finally:
                device.stop()
                results.append(result)
                write_json(args.out / "fullscreen-return-summary.json", results)
                print(json.dumps({"fullscreen_return": version, "status": result["status"]}), flush=True)
    finally:
        if benchmark is not None:
            benchmark.device.stop()


if __name__ == "__main__":
    main()
