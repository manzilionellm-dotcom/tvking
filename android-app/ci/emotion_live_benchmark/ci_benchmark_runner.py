#!/usr/bin/env python3
"""One KVM AVD, exact Test7/Test9, synthetic localhost streams only.

This process owns all emulator/fixture/audio children and never publishes
anything. Export evidence only from --out; --work contains transient SDK
logs, synthetic input URL files, and media. No provider-input option exists.
"""

import argparse
import json
import os
import selectors
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from ci_verify_inputs import InputError, load_config
from playback_benchmark import PACKAGE, script_hashes
from witness_server import write_json

ROOT = Path(__file__).resolve().parent


class Stop(RuntimeError):
    pass


def read(path, fallback=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return fallback


class Runner:
    def __init__(self, args):
        self.args = args
        self.config = load_config(args.config)
        self.work, self.out = args.work.resolve(), args.out.resolve()
        self.work.mkdir(parents=True, exist_ok=True)
        self.out.mkdir(parents=True, exist_ok=True)
        if self.work == self.out or self.work in self.out.parents or self.out in self.work.parents:
            raise Stop("work_and_evidence_must_be_separate_directories")
        self.serial = "emulator-5554"
        self.children = []
        self.handles = []
        self.stages = []
        # Leave time for cleanup and evidence upload inside the 180-minute
        # job even if one of the bounded UI stages hangs repeatedly.
        self.deadline = time.monotonic()+145*60
        self.env = os.environ.copy()
        for key in ("GITHUB_TOKEN", "GH_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "ACTIONS_RUNTIME_TOKEN"):
            self.env.pop(key, None)
        self.env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", PYTHONUNBUFFERED="1")
        self.fixture = self.work / "fixture"
        self.proxy_stats = self.work / "proxy-stats.json"
        self.apk = {}
        for role, directory in (("baseline", args.baseline_dir), ("candidate", args.candidate_dir)):
            found = list(directory.rglob(self.config[role]["apk_filename"]))
            if len(found) != 1:
                raise Stop(role+"_single_apk_required")
            self.apk[role] = found[0].resolve()
        self.result = {"profile": args.profile, "status": "preparing", "physical_device": False,
            "private_source_used": False, "source_media": "Locally generated FFmpeg testsrc2/sine only",
            "source_media_formats": "H264/AAC, 640x360 at 25fps; HD/HEVC not covered",
            "harness_sha256": script_hashes(), "stages": self.stages,
            "publication_performed_by_this_job": False,
            "inherited_version_changes": "Test9 also contains intervening upstream visual/presentation changes. Any measured difference is a whole-build comparison, not isolated causal attribution to the preview patch."}
        self.persist()

    def persist(self):
        write_json(self.out / "run-status.json", self.result)

    def start(self, name, argv, stdin=subprocess.DEVNULL, env=None):
        handle = (self.work / (name+".log")).open("wb")
        self.handles.append(handle)
        child = subprocess.Popen([str(x) for x in argv], stdin=stdin, stdout=handle, stderr=subprocess.STDOUT,
            env=env or self.env, start_new_session=True)
        self.children.append((name, child))
        return child

    def command(self, argv, timeout=30, input_bytes=None, check=True):
        try:
            process = subprocess.run([str(x) for x in argv], input=input_bytes, capture_output=True,
                                     timeout=timeout, env=self.env)
        except subprocess.TimeoutExpired:
            raise Stop("runtime_command_timeout") from None
        if check and process.returncode:
            raise Stop("runtime_command_failed")
        return process

    def adb(self, *args, **kwargs):
        return self.command(["adb", "-s", self.serial, *args], **kwargs)

    def port_ready(self, port, process, timeout=90):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise Stop("local_fixture_process_exited")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=.5):
                    return
            except OSError:
                time.sleep(.2)
        raise Stop("local_fixture_start_timeout")

    def stage(self, name, script, arguments, timeout):
        timeout = min(timeout, self.deadline-time.monotonic())
        if timeout < 30:
            raise Stop("runner_time_budget_exhausted_unexecuted_stages_remain")
        record = {"stage": name, "status": "running", "start_unix": time.time()}
        self.stages.append(record)
        self.persist()
        print(json.dumps({"stage": name, "status": "running"}), flush=True)
        stderr = (self.work / (name+"-stderr.log")).open("wb")
        self.handles.append(stderr)
        process = subprocess.Popen([sys.executable, str(ROOT/script), *map(str, arguments)],
            stdout=subprocess.PIPE, stderr=stderr, text=True, env=self.env, start_new_session=True)
        self.children.append((name, process))
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        deadline = time.monotonic()+timeout
        timed_out = False
        while selector.get_map():
            if time.monotonic() >= deadline:
                timed_out = True
                os.killpg(process.pid, signal.SIGTERM)
                break
            for key, _ in selector.select(1):
                line = key.fileobj.readline()
                if not line:
                    selector.unregister(key.fileobj)
                    continue
                try:
                    value = json.loads(line)
                except ValueError:
                    continue
                # Child helpers intentionally print only fixed progress JSON.
                # Never echo tool stderr, command arguments, or full URLs.
                if isinstance(value, dict):
                    allowed = {k: v for k, v in value.items() if k in {
                        "trial", "status", "failure", "ttff_observed_upper_ms", "stage", "ui", "repetition",
                        "qualification_stage", "qualification_status", "reference", "video_status",
                        "variants_status", "audio", "audio_calibration", "wrong_frequency_control", "fullscreen_return"}}
                    print(json.dumps({"stage": name, **allowed}), flush=True)
        selector.close()
        try:
            returncode = process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            returncode = process.wait()
        record.update(status="timeout" if timed_out else "finished", returncode=returncode,
                      end_unix=time.time())
        self.persist()
        return returncode == 0 and not timed_out

    def stop_players(self, timeout=12):
        for package in (PACKAGE, "is.xyz.mpv"):
            self.adb("shell", "am", "force-stop", package, check=False)
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            stats = read(self.fixture/"server-stats.json", {})
            if stats.get("active") == 0:
                return
            time.sleep(.1)
        raise Stop("previous_fixture_stream_not_released")

    def start_runtime(self):
        if not Path("/dev/kvm").exists() or not os.access("/dev/kvm", os.R_OK | os.W_OK):
            raise Stop("kvm_required_no_software_fallback")
        sdk = Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or "")
        emulator = sdk / "emulator/emulator"
        if not emulator.is_file():
            raise Stop("android_emulator_missing")
        accel = self.command([emulator, "-accel-check"], check=False)
        if accel.returncode:
            raise Stop("kvm_acceleration_check_failed")
        fixture_args = [sys.executable, ROOT/"witness_server.py", "--directory", self.fixture,
                        "--extra-channels", str(self.config["measurements"]["extra_channels"])]
        if self.config["measurements"].get("idle_first"):
            fixture_args.append("--idle-first")
        fixture = self.start("fixture", fixture_args)
        self.port_ready(18472, fixture, 120)
        proxy = self.start("tcp-proxy", [sys.executable, ROOT/"local_fixture_proxy.py", "--stats", self.proxy_stats])
        self.port_ready(18479, proxy, 15)
        pulse_ready = False
        if shutil.which("pulseaudio") and shutil.which("pactl"):
            pulse = self.start("pulseaudio", ["pulseaudio", "--daemonize=no", "--exit-idle-time=-1",
                "--use-pid-file=no", "--disable-shm=yes", "--log-target=stderr", "-n",
                "-L", "module-null-sink sink_name=emotion_qa rate=48000 channels=2",
                "-L", "module-native-protocol-tcp listen=127.0.0.1 port=14713 auth-ip-acl=127.0.0.1"])
            for _ in range(30):
                response = self.command(["pactl", "-s", "tcp:127.0.0.1:14713", "list", "short", "sinks"], check=False)
                if b"emotion_qa" in response.stdout:
                    pulse_ready = True
                    break
                if pulse.poll() is not None:
                    break
                time.sleep(.2)
        self.result["host_audio_backend"] = "PulseAudio sink available; capture not yet qualified" if pulse_ready else "unavailable; no first-sound claim"
        self.pulse_ready = pulse_ready
        profile = self.args.profile
        image = "system-images;android-30;google_apis;x86_64" if profile == "phone" else "system-images;android-36;android-tv;x86_64"
        model = "pixel_2" if profile == "phone" else "tv_1080p"
        self.env["ANDROID_AVD_HOME"] = str(self.work/"avd")
        (self.work/"avd").mkdir()
        self.command(["avdmanager", "create", "avd", "--force", "--name", "emotion_live_qa",
            "--package", image, "--device", model], input_bytes=b"no\n", timeout=60)
        emulator_env = self.env.copy()
        argv = [emulator, "-avd", "emotion_live_qa", "-port", "5554", "-no-window", "-no-snapshot",
            "-wipe-data", "-no-boot-anim", "-gpu", "swiftshader", "-accel", "on", "-memory", "3072",
            "-cores", "2", "-dns-server", "127.0.0.1", "-http-proxy", "http://127.0.0.1:18479",
            "-camera-back", "none", "-camera-front", "none"]
        if pulse_ready:
            emulator_env.update(PULSE_SERVER="tcp:127.0.0.1:14713", QEMU_AUDIO_DRV="pa")
            argv += ["-audio", "pa"]
        emulator_child = self.start("emulator", argv, env=emulator_env)
        origin = time.monotonic()
        while time.monotonic()-origin < 600:
            if emulator_child.poll() is not None:
                raise Stop("emulator_exited_before_boot")
            boot = self.adb("shell", "getprop", "sys.boot_completed", timeout=10, check=False)
            if boot.returncode == 0 and boot.stdout.strip() == b"1":
                break
            time.sleep(3)
        else:
            raise Stop("emulator_boot_timeout")
        self.result["boot_seconds"] = round(time.monotonic()-origin, 3)
        self.result["runtime"] = {"cpu_backend": "KVM, -accel on, no TCG fallback", "renderer": "SwiftShader",
            "virtual_cpus": 2, "ram_mib": 3072, "image": image, "tcp_proxy": "local fixtures only",
            "udp_isolation": False, "audio_disabled_by_harness": False,
            "preview_audio_policy": "muted", "no_physical_tv_fluidity_claim": True}
        version_output = self.command([emulator, "-version"], check=False).stdout.decode(errors="replace")
        for line in version_output.splitlines():
            if line.startswith("Android emulator version "):
                self.result["runtime"]["emulator_version"] = line[:180]
                break
        self.persist()
        if not self.stage("tcp-proxy-qualification", "verify_device_proxy.py", ["--serial", self.serial,
            "--profile", profile, "--stats", self.proxy_stats, "--out", self.out/"tcp-proxy.json"], 90):
            raise Stop("emulator_tcp_proxy_unqualified_no_app_launched")
        proof = read(self.out/"tcp-proxy.json", {})
        if proof.get("emulator_tcp_proxy_routing_qualified") is not True:
            raise Stop("emulator_tcp_proxy_unqualified_no_app_launched")
        self.adb("reverse", "tcp:18472", "tcp:18472")

    def create_plan(self):
        plan = dict(self.config["measurements"])
        plan.update(profile=self.args.profile, serial=self.serial,
            playlist_url_file=str(self.fixture/"playlist-url.txt"), server_stats_file=str(self.fixture/"server-stats.json"),
            server_control_file=str(self.fixture/"control.json"), scenarios=["cold", "warm"],
            emulator_launch_requested=self.result["runtime"],
            fixture_display_order=read(self.fixture/"server-stats.json", {}).get("baseChannelOrder"),
            versions=[{"id": ident, "apk": str(self.apk[role]), "sha256": self.config[role]["apk_sha256"],
                "version": self.config[role]["version_name"], "code": self.config[role]["version_code"],
                "app_commit": self.config[role]["app_commit"]}
                for ident, role in (("before", "baseline"), ("after", "candidate"))])
        self.plan = self.work/"plan.json"
        write_json(self.plan, plan)

    def run(self):
        self.start_runtime()
        self.create_plan()
        base = ["--serial", self.serial, "--profile", self.args.profile,
                "--source-file", self.fixture/"playlist-url.txt"]
        for role in ("baseline", "candidate"):
            self.stop_players()
            self.stage(role+"-qualification", "qualify_apk.py", [*base, "--apk", self.apk[role],
                "--expected-sha", self.config[role]["apk_sha256"], "--expected-catalogue-count", "603",
                "--out", self.out/(role+"-qualification")], 600)
        candidate = read(self.out/"candidate-qualification/qualification.json", {})
        if candidate.get("status") == "pass":
            # Preserve the requested clip even if the immutable baseline or
            # independent reference later blocks comparative timing series.
            # The clip is its own functional evidence, never a benchmark row.
            self.stop_players()
            try:
                self.stage("demo", "playback_benchmark.py", ["--plan", self.plan,
                    "--out", self.out/"demo", "--demo-only"], 600)
            finally:
                self.stop_players()
            self.result["application_checks"] = {
                "candidate_demo": read(self.out/"demo/demo-proof.json", {}).get("verdict", "not_executed"),
                "candidate_fullscreen_return": "not_executed", "variants": "not_executed"}
            self.persist()
        self.stop_players()
        self.stage("independent-reference", "qualify_reference.py", [*base, "--apk", self.args.reference_apk,
            "--stats-file", self.fixture/"server-stats.json", "--out", self.out/"reference"], 300)
        reference = read(self.out/"reference/reference-result.json", {})
        baseline = read(self.out/"baseline-qualification/qualification.json", {})
        self.result["qualifications"] = {"baseline": baseline.get("status"), "candidate": candidate.get("status"),
            "baseline_preview": baseline.get("preview", {}).get("status"),
            "baseline_fullscreen": baseline.get("fullscreen", {}).get("status"),
            "reference_video": reference.get("video", {}).get("status")}
        self.result["independent_reference_verdict"] = "pass" if reference.get("video", {}).get("status") == "success" else "fail"
        self.result["independent_reference_limit"] = (None if self.result["independent_reference_verdict"] == "pass" else
            "Independent reference not qualified. The synthetic moving witness was proven in Emotion; A/B observations remain useful, but independent-player comparison and its causal conclusion remain unvalidated.")
        self.persist()
        if candidate.get("status") != "pass":
            raise Stop("candidate_journey_not_qualified_series_not_executed")
        # A reproducible preview/fullscreen timeout can be the baseline bug,
        # not a reason to censor its cold starts. Require only verified
        # import and an actually delivered/observed selection. Fullscreen
        # soak qualifies its own initial moving image independently.
        if (not baseline.get("import_count", {}).get("entire_catalogue_count_verified")
                or baseline.get("preview_selection_verified") is not True
                or baseline.get("preview", {}).get("status") not in ("success", "timeout")):
            raise Stop("baseline_import_or_selection_unqualified_series_not_executed")
        # A failed independent-player check remains a failed final verdict.
        # It does not erase useful A/B trials after both imports/selections
        # and the candidate's actual moving-video journey were qualified.
        for name, flag, timeout in [("startup", None, 6000), ("soak", "--soak-only", 2100),
                                   ("ui", "--ui-only", 2700)]:
            self.stop_players()
            arguments = ["--plan", self.plan, "--out", self.out/name]
            if flag:
                arguments.append(flag)
            self.stage(name, "playback_benchmark.py", arguments, timeout)
        self.stop_players()
        self.stage("fullscreen-return", "ci_fullscreen_return.py", ["--plan", self.plan,
            "--out", self.out/"fullscreen-return"], 900)
        self.audio()
        self.variants()
        self.result["status"] = "execution_complete"
        self.result["application_checks"] = {
            "candidate_demo": read(self.out/"demo/demo-proof.json", {}).get("verdict", "not_executed"),
            "candidate_fullscreen_return": next((x.get("status") for x in read(self.out/"fullscreen-return/fullscreen-return-summary.json", [])
                if x.get("version") == "after"), "not_executed"),
            "variants": read(self.out/"variants/variants-result.json", {}).get("status", "not_executed")}
        self.result["candidate_regression_gate_scope"] = ["candidate_demo", "candidate_fullscreen_return", "variants"]
        self.result["candidate_regression_verdict"] = ("pass" if all(
            value == "pass" for value in self.result["application_checks"].values()) else "not_all_checks_passed")
        if self.result["candidate_regression_verdict"] != "pass":
            self.result["status"] = "execution_complete_with_candidate_check_failure"
        if self.result["independent_reference_verdict"] != "pass":
            self.result["status"] = ("execution_complete_with_reference_failure"
                if self.result["candidate_regression_verdict"] == "pass"
                else "execution_complete_with_candidate_and_reference_failure")
        if any(x["returncode"] != 0 for x in self.stages if "returncode" in x):
            self.result["status"] = "execution_incomplete"
        self.persist()

    def audio(self):
        self.stop_players()
        if not self.pulse_ready or not shutil.which("pacat"):
            write_json(self.out/"audio-summary.json", {"status": "not_measured", "reason": "host_pcm_backend_unavailable"})
            return
        zero = open("/dev/zero", "rb")
        self.handles.append(zero)
        primer = self.start("audio-silence-primer", ["pacat", "--playback", "--server=tcp:127.0.0.1:14713",
            "--device=emotion_qa", "--raw", "--rate=48000", "--channels=2", "--format=s16le", "--latency-msec=20"], stdin=zero)
        try:
            self.stage("audio-calibration", "audio_probe.py", ["--calibrate", self.out/"audio-calibration"], 45)
            calibration = self.out/"audio-calibration/host-calibration.json"
            if calibration.is_file():
                self.stage("audio-qualification", "ci_audio_qualification.py", ["--plan", self.plan,
                    "--calibration", calibration, "--out", self.out/"audio"], 900)
        finally:
            if primer.poll() is None:
                primer.terminate()
                primer.wait(timeout=10)

    def variants(self):
        self.stop_players()
        directory = self.work/"variants"
        process = self.start("variant-fixture", [sys.executable, ROOT/"variant_server.py", "--directory", directory,
            "--media-directory", self.fixture])
        self.port_ready(18474, process, 15)
        try:
            self.stage("variant-favorites", "qualify_variants.py", ["--apk", self.apk["candidate"],
                "--expected-sha", self.config["candidate"]["apk_sha256"], "--source-file", directory/"playlist-url.txt",
                "--serial", self.serial, "--profile", self.args.profile, "--out", self.out/"variants"], 900)
            if (directory/"server-stats.json").is_file():
                shutil.copyfile(directory/"server-stats.json", self.out/"variant-fixture-stats.json")
        finally:
            self.stop_players()
            process.terminate()
            process.wait(timeout=10)

    def finish(self):
        # All files copied here come from our generated fixture and contain
        # aliases/counters only. Raw emulator logs and source inputs stay out.
        for source, target in [(self.fixture/"server-stats.json", "fixture-stats.json"),
                               (self.fixture/"fixture-metadata.json", "fixture-metadata.json"),
                               (self.proxy_stats, "proxy-stats.json")]:
            if source.is_file():
                shutil.copyfile(source, self.out/target)
        self.persist()
        lines = ["# Emotion TV — "+self.args.profile, "", "Status: `"+self.result["status"]+"`.", "",
            "Synthetic local H264/AAC only. No private playlist and no physical device. Test7 vs Test9 whole-build comparison.",
            "First-image numbers are external screenshot upper bounds, including ADB/capture overhead. Preview is muted.", "",
            "| Version | Scenario | Timed selections | Eligible starts | Timeouts | Setup failures | Not executed | Median upper ms | p95 upper ms |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
        summary = read(self.out/"startup/summary.json", {}).get("summary", [])
        for row in summary:
            fields = [row.get(k) for k in ("version", "scenario", "timed_selection_attempts", "eligible_successful_starts",
                "eligible_timeouts", "setup_failures", "not_executed_cases", "median_observed_upper_ms", "p95_nearest_rank_observed_upper_ms")]
            lines.append("| "+" | ".join("—" if v is None else str(round(v, 2)) if isinstance(v, float) else str(v) for v in fields)+" |")
        if not summary:
            lines += ["", "No startup series executed; inspect the qualification result and fixed failure code."]
        lines += ["", "## Candidate regression gate", "",
            "Verdict: `"+self.result.get("candidate_regression_verdict", "not_executed")+"`.", "",
            "| Candidate check | Observed verdict |", "|---|---|"]
        for check in ("candidate_demo", "candidate_fullscreen_return", "variants"):
            lines.append("| "+check+" | "+str(self.result.get("application_checks", {}).get(check, "not_executed"))+" |")
        lines += ["", "The three candidate checks must pass for the job to succeed. Expected Test7 failures do not fail this gate.",
            "This gate is not a blanket performance verdict: startup sample sizes/failures, UI, soak and audio retain their separate evidence and limits."]
        lines += ["", "## Independent reference", "",
            "Verdict: `"+self.result.get("independent_reference_verdict", "not_executed")+"`.",
            "An unqualified mpv reference keeps the final job non-green. It does not discard qualified synthetic A/B observations; the independent-player comparison remains incomplete."]
        if self.result.get("independent_reference_limit"):
            lines += ["", self.result["independent_reference_limit"]]
        lines += ["", "Eligible cold timings exclude a source opened before selection. Failed warm anchors are separate from timed zaps.",
            "Interrupted/failed stages remain visible in run-status.json. Missing metrics are unknown, never zero.",
            "Video decoder drop counters were not extracted from these unchanged APKs. Android gfxinfo covers window rendering only. Sub-screenshot interruptions can be missed.",
            "Audio, if qualified, is a separate single-sample host-PCM observation per build at voluntary fullscreen; no audio speed gain is claimed.",
            "TCP proxy qualification does not prove UDP isolation. No France2/TF1/France3, HD or HEVC validation is implied.", ""]
        (self.out/"decision.md").write_text("\n".join(lines))

    def close(self):
        try:
            self.adb("shell", "am", "force-stop", PACKAGE, timeout=5, check=False)
            self.adb("shell", "am", "force-stop", "is.xyz.mpv", timeout=5, check=False)
        except Stop:
            pass
        for _, child in reversed(self.children):
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                    child.wait(timeout=8)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
        for handle in self.handles:
            handle.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--profile", required=True, choices=("phone", "tv"))
    parser.add_argument("--baseline-dir", required=True, type=Path)
    parser.add_argument("--candidate-dir", required=True, type=Path)
    parser.add_argument("--reference-apk", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    runner = None
    try:
        runner = Runner(args)
        runner.run()
    except (Stop, InputError) as error:
        if runner is None:
            args.out.mkdir(parents=True, exist_ok=True)
            write_json(args.out/"run-status.json", {"status": "blocked", "reason": str(error)})
        else:
            runner.result.update(status="blocked", reason=str(error))
        print(json.dumps({"status": "blocked", "reason": str(error)}), flush=True)
    except Exception as error:
        if runner is not None:
            runner.result.update(status="harness_error", reason=type(error).__name__)
        print(json.dumps({"status": "harness_error", "reason": type(error).__name__}), flush=True)
    finally:
        if runner is not None:
            runner.close()
            runner.finish()
    raise SystemExit(0 if runner is not None and runner.result["status"] == "execution_complete"
        and runner.result.get("candidate_regression_verdict") == "pass" else 2)


if __name__ == "__main__":
    main()
