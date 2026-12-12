#!/usr/bin/env python3
"""Lecteur indépendant mpv officiel, même AVD et même mire que Emotion."""

import argparse
import io
import json
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from playback_benchmark import Benchmark, Device, QAError, sha256
from witness_server import write_json

MPV = "is.xyz.mpv"
EXPECTED = "347cef5d0c2fe76ec95e19685597ad5d208e5309cc0642d51ae656b125ce1d07"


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
              "sha256": sha256(args.apk), "stage": "hash_check", "audio_first_ms": None}
    device = None
    try:
        if result["sha256"] != EXPECTED:
            raise QAError("official_reference_digest_mismatch")
        source = urlsplit(args.source_file.read_text().strip())
        if source.hostname not in ("127.0.0.1", "localhost"):
            raise QAError("local_synthetic_source_required")
        media = f"{source.scheme}://{source.netloc}/live/qa/qa/2.ts"
        device = Device(args.serial, args.profile)
        device.stop()
        device.shell("am", "force-stop", MPV, check=False)
        deadline = time.monotonic()+8
        while time.monotonic() < deadline:
            if json.loads(args.stats_file.read_text())["active"] == 0:
                break
            time.sleep(.1)
        else:
            raise QAError("previous_stream_not_released")
        result["stage"] = "installing_official_reference"
        write_json(args.out / "reference-progress.json", result)
        output = device.adb("install", "--no-streaming", "-r", str(args.apk), timeout=180)
        if b"Success" not in output:
            raise QAError("reference_install_failed")
        device.adb("reverse", f"tcp:{source.port}", f"tcp:{source.port}")
        raw, _, _ = device.screenshot()
        width, height = Image.open(io.BytesIO(raw)).size
        observer = Benchmark.__new__(Benchmark)
        observer.device, observer.out, observer.plan, observer.timeout = device, args.out, {}, 30
        result["stage"] = "playing_same_synthetic_url"
        write_json(args.out / "reference-progress.json", result)
        stats_before = json.loads(args.stats_file.read_text())
        action = lambda: device.shell("am", "start", "-W", "-n", MPV+"/.MPVActivity",
                                      "-a", "android.intent.action.VIEW", "-d", media, "-t", "video/mp2t")
        result["video"] = observer.observe(action, [0, 0, width, height], "B", "reference-video")
        raw, _, _ = device.screenshot()
        (args.out / "reference-final-screen.png").write_bytes(raw)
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
            device.shell("am", "force-stop", MPV, check=False)
        write_json(args.out / "reference-result.json", result)
        print(json.dumps({"reference": result.get("status"), "stage": result["stage"],
                          "video_status": result.get("video", {}).get("status"), "failure": result.get("failure")}), flush=True)


if __name__ == "__main__":
    main()
