#!/usr/bin/env python3
"""Bounded independent audio control; no new APK or long playback series."""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SHARED = ROOT.parent/"emotion_live_benchmark"
sys.path.insert(0, str(SHARED))

from ci_benchmark_runner import Runner, Stop, read
from ci_verify_inputs import InputError
from playback_benchmark import sha256
from witness_server import write_json


class AudioRunner(Runner):
    def __init__(self, args):
        super().__init__(args)
        candidate = self.config["candidate"]
        if (candidate["run_id"] != 48965435013 or candidate["artifact_id"] != 16612653674
                or candidate["app_commit"] != "009ca4098ef934e8729afa4f97b8fa02772faa99"
                or candidate["apk_sha256"] != "de6c7ee4ef7d340e6ec255281e38f943bb38fc36a2f1dfd25d2d402e0102dd4b"):
            raise Stop("audio_job_requires_exact_test9_artifact")
        self.deadline = time.monotonic()+12*60
        # start_runtime already sets the private Pulse server. This explicit
        # sink selection applies before QEMU starts, never to another project.
        self.env["PULSE_SINK"] = "emotion_qa"
        self.result.pop("inherited_version_changes", None)
        self.result.update(scope="One Android audio positive control then one Test7/Test9 observation each; no soak or n=20 series",
            audio_harness_sha256={path.name: sha256(path) for path in ROOT.glob("*.py")},
            ci_harness_commit=os.environ.get("GITHUB_SHA"), physical_speaker_audio=False,
            performance_gain_claim=False, publication_performed_by_this_job=False,
            initial_volume_preserved_in_evidence=True, explicit_emulator_sink="emotion_qa")
        self.persist()

    def run(self):
        self.start_runtime()
        self.create_plan()
        self.stop_players()
        if not self.pulse_ready or not shutil.which("pacat"):
            raise Stop("private_host_audio_sink_unavailable")
        zero = open("/dev/zero", "rb")
        self.handles.append(zero)
        primer = self.start("audio-silence-primer", ["pacat", "--playback", "--server=tcp:127.0.0.1:14713",
            "--device=emotion_qa", "--raw", "--rate=48000", "--channels=2", "--format=s16le", "--latency-msec=20"], stdin=zero)
        try:
            if not self.stage("host-capture-calibration", "audio_probe.py", ["--calibrate", self.out/"host-calibration"], 45):
                raise Stop("host_capture_calibration_stage_failed")
            finished = self.stage("android-audio-path", ROOT/"qualify_audio_path.py", ["--plan", self.plan,
                "--reference-apk", self.args.reference_apk,
                "--calibration", self.out/"host-calibration/host-calibration.json", "--out", self.out/"audio-path"], 10*60)
            summary = read(self.out/"audio-path/audio-path-summary.json", {})
            self.result["android_to_host_pcm_qualified"] = summary.get("android_to_host_pcm_qualified")
            self.result["audio_path_verdict"] = summary.get("status", "not_completed")
            self.result["status"] = "pass" if finished and summary.get("status") == "pass" else "observed_failure"
            self.stop_players()
        finally:
            if primer.poll() is None:
                primer.terminate()
                try:
                    primer.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    primer.kill()
                    primer.wait(timeout=5)
        self.persist()

    def finish(self):
        for source, target in ((self.fixture/"server-stats.json", "fixture-stats.json"),
                               (self.fixture/"fixture-metadata.json", "fixture-metadata.json"),
                               (self.proxy_stats, "proxy-stats.json")):
            if source.is_file():
                shutil.copyfile(source, self.out/target)
        self.persist()
        summary = read(self.out/"audio-path/audio-path-summary.json", {})
        lines = ["# Emotion TV — Android audio path", "", "Profile: `"+self.args.profile+"`.",
            "Status: `"+self.result["status"]+"`.", "",
            "Android-to-host PCM positive control: `"+str(summary.get("android_to_host_pcm_qualified", "not_observed"))+"`.",
            "The app trials run only after the independent Android player renders moving witness B and its 440Hz AAC tone reaches the dedicated host sink.",
            "Host-only calibration does not qualify the Android path. All source connections are serial and the APK bytes are unchanged.", "",
            "| Version | Fullscreen video | Fullscreen audio qualified | First-sound timing qualified | Preview mute | Observed music index | Result |",
            "|---|---|---|---|---|---:|---|"]
        for row in summary.get("qualifications", []):
            values = [row.get("version"), row.get("fullscreen_video", {}).get("status"),
                row.get("fullscreen_audio_qualified"), row.get("first_sound_timing_qualified"),
                row.get("preview_mute", {}).get("status"),
                row.get("fullscreen_diagnostics", {}).get("android", {}).get("music_volume", {}).get("index"), row.get("status")]
            lines.append("| "+" | ".join("not observed" if value is None else str(value) for value in values)+" |")
        lines += ["", "One observation per APK and profile. No median/p95 or before/after speed gain is claimed.",
            "A muted-preview verdict requires a moving preview, the independent Android positive control, and positive fullscreen audio in the same APK observation.",
            "Volumes are explicitly normalized only in this fresh disposable AVD. Initial states and every normalization are preserved in structured diagnostics.",
            "AudioTrack state and Pulse routing support diagnosis; the decoded tone itself remains the audio evidence. Missing fields are unknown.",
            "Host PCM is not a physical-speaker recording, and a new qualification cannot retroactively qualify the earlier all-zero captures.", ""]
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
        raise Stop("audio_runner_terminated")

    signal.signal(signal.SIGTERM, terminate)
    try:
        runner = AudioRunner(args)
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
