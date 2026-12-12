#!/usr/bin/env python3
"""Independent bounded KVM job for Test9's three rapid-preview bursts only."""

import argparse
import json
import os
import shutil
import signal
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SHARED = ROOT.parent / "emotion_live_benchmark"
sys.path.insert(0, str(SHARED))

from ci_benchmark_runner import Runner, Stop, read
from ci_verify_inputs import InputError
from playback_benchmark import sha256
from witness_server import write_json


class RapidRunner(Runner):
    def __init__(self, args):
        super().__init__(args)
        candidate = self.config["candidate"]
        if (candidate["run_id"] != 48965435013 or candidate["artifact_id"] != 16612653674
                or candidate["app_commit"] != "009ca4098ef934e8729afa4f97b8fa02772faa99"
                or candidate["apk_sha256"] != "de6c7ee4ef7d340e6ec255281e38f943bb38fc36a2f1dfd25d2d402e0102dd4b"):
            raise Stop("rapid_job_requires_exact_test9_artifact")
        self.deadline = time.monotonic()+30*60
        self.result.pop("inherited_version_changes", None)
        self.result.update(scope="Three Test9 rapid preview bursts only; no startup, soak or before/after benchmark",
            participating_app="Test9 only; baseline and official reference are verified but never installed or launched",
            requested_bursts=3, requested_commands_per_burst=19,
            retention_observation_seconds=8, configuration_helper_base_commit="4bc5fb9aebb74a57ce700d3826fc2a08fe03259f",
            rapid_harness_sha256={path.name: sha256(path) for path in ROOT.glob("*.py")},
            ci_harness_commit=os.environ.get("GITHUB_SHA"), app_commit=candidate["app_commit"],
            app_sha256=candidate["apk_sha256"], publication_performed_by_this_job=False)
        self.persist()

    def run(self):
        self.start_runtime()  # Includes strict emulator TCP-proxy gate before any app.
        self.create_plan()    # Keeps the standard immutable APK/source fields.
        self.stop_players()
        finished = self.stage("rapid-preview-video", ROOT/"qualify_rapid_video.py",
            ["--plan", self.plan, "--out", self.out/"rapid-video"], 15*60)
        summary = read(self.out/"rapid-video/rapid-video-summary.json", {})
        self.result["rapid_video_verdict"] = summary.get("status", "not_completed")
        self.result["burst_statuses"] = [row.get("status") for row in summary.get("rows", [])]
        self.stop_players()
        self.result["status"] = "pass" if finished and summary.get("status") == "pass" else "observed_failure"
        self.persist()

    def finish(self):
        for source, target in ((self.fixture/"server-stats.json", "fixture-stats.json"),
                               (self.fixture/"fixture-metadata.json", "fixture-metadata.json"),
                               (self.proxy_stats, "proxy-stats.json")):
            if source.is_file():
                shutil.copyfile(source, self.out/target)
        self.persist()
        summary = read(self.out/"rapid-video/rapid-video-summary.json", {})
        lines = ["# Emotion TV — rapid preview qualification", "", "Profile: `"+self.args.profile+"`.",
            "Status: `"+self.result["status"]+"`.", "",
            "Immutable Test9; three synthetic A/B bursts only. This is not an n=20 benchmark and measures no gain against Test7.",
            "Separate KVM emulator per profile, H264/AAC local fixtures, source max_connections=1. No private source or physical device.",
            "The two video checks require matching witness markers and subsequent motion. They start after the action, not at channel selection.", "",
            "| Burst | Initial | Final | Issued commands | Immediate video | Late video | Target absent samples | Overlap refusals | Confirmed stop | Result |",
            "|---|---|---|---:|---|---|---:|---:|---|---|"]
        for row in summary.get("rows", []):
            fields = [row.get("repetition"), row.get("initial_channel"), row.get("final_channel"),
                row.get("commands_issued"), row.get("immediate_video", {}).get("status"),
                row.get("late_video", {}).get("status"), row.get("retention", {}).get("target_absent_samples"),
                row.get("overlap_refusals"),
                row.get("stop", {}).get("confirmed"), row.get("status")]
            lines.append("| "+" | ".join("not observed" if value is None else str(value) for value in fields)+" |")
        lines += ["", "Selection and TV focus retain separate evidence in each result.json. Command count does not prove that every intermediate channel was rendered.",
            "Eight seconds of sampled retention look for a late old-channel image, followed by another moving-image proof. PASS also requires zero target-absent samples; missing counters are unqualified. Sub-capture events may be missed.",
            "No decoder drops, first sound, real-TV fluidity or private-channel playback claim follows from this qualification.", ""]
        (self.out/"decision.md").write_text("\n".join(lines))


def main():
    parser = argparse.ArgumentParser()
    for name in ("config", "baseline-dir", "candidate-dir", "reference-apk", "work", "out"):
        parser.add_argument("--"+name, required=True, type=Path)
    parser.add_argument("--profile", choices=("phone", "tv"), required=True)
    args = parser.parse_args()
    os.umask(0o077)
    runner = None

    def terminate(_signal, _frame):
        raise Stop("rapid_runner_terminated")

    signal.signal(signal.SIGTERM, terminate)
    try:
        runner = RapidRunner(args)
        runner.run()
    except (Stop, InputError) as error:
        if runner is None:
            args.out.mkdir(parents=True, exist_ok=True)
            write_json(args.out/"run-status.json", {"status": "blocked", "reason": str(error)})
        else:
            runner.result.update(status="blocked", reason=str(error))
        print(json.dumps({"status": "blocked", "failure": str(error)}), flush=True)
    except Exception as error:
        if runner is not None:
            runner.result.update(status="harness_error", reason=type(error).__name__)
        print(json.dumps({"status": "harness_error", "failure": type(error).__name__}), flush=True)
    finally:
        if runner is not None:
            runner.close()
            runner.finish()
    raise SystemExit(0 if runner is not None and runner.result["status"] == "pass" else 2)


if __name__ == "__main__":
    main()
