#!/usr/bin/env python3
"""Capture PCM hôte : son effectivement reçu dans le sink de l'émulateur.

Ce n'est pas le son d'un haut-parleur physique. Les horodatages PulseAudio
conservés dans NUT donnent une observation de la sortie hôte. Aucune durée
de calibration n'est soustraite artificiellement au résultat.
"""

import argparse
import bisect
import json
import signal
import subprocess
import threading
import time
import wave
from pathlib import Path

import numpy as np

from witness_server import write_json

SERVER = "tcp:127.0.0.1:14713"


class AudioCapture:
    def __init__(self, path, seconds=30):
        self.path = Path(path)
        self.started_wall_ns = time.time_ns()
        self.process = subprocess.Popen(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error",
            "-y", "-copyts", "-f", "pulse", "-server", SERVER, "-sample_rate", "48000",
            "-channels", "2", "-fragment_size", "1920", "-wallclock", "1", "-i", "emotion_qa.monitor",
            "-c:a", "pcm_s16le", "-avoid_negative_ts", "disabled",
            "-f", "nut", str(self.path)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        # -t avec des PTS Unix absolus peut clore le muxer avant le premier
        # paquet. Borner le processus au temps hôte conserve ces PTS intacts.
        self.timer = threading.Timer(seconds, self._finish)
        self.timer.daemon = True
        self.timer.start()

    def _finish(self):
        if self.process.poll() is None:
            try:
                self.process.send_signal(signal.SIGINT)
            except ProcessLookupError:
                pass

    def stop(self):
        self.timer.cancel()
        self._finish()
        try:
            _, stderr = self.process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            _, stderr = self.process.communicate()
        if not self.path.exists() or self.path.stat().st_size < 4096:
            return {"status": "capture_unavailable", "returncode": self.process.returncode,
                    "reason": "no_audio_container_created"}
        return {"status": "captured", "returncode": self.process.returncode,
                "bytes": self.path.stat().st_size, "capture_started_wall_ns": self.started_wall_ns}


def find_tone(path, frequency=440, after_wall_ns=None, until_wall_ns=None):
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
        "stream=sample_rate,channels:packet=pts_time,duration_time:frame=best_effort_timestamp_time,nb_samples",
        "-show_packets", "-show_frames", "-of", "json", str(path)],
        capture_output=True, timeout=30)
    if probe.returncode:
        return {"status": "unreadable_capture"}
    meta = json.loads(probe.stdout)
    # ffprobe peut réunir les deux listes sous packets_and_frames.
    mixed = meta.get("packets_and_frames", [])
    packets = [p for p in meta.get("packets", [])+mixed if "pts_time" in p]
    frames = [f for f in meta.get("frames", [])+mixed if "nb_samples" in f and "best_effort_timestamp_time" in f]
    if not packets:
        return {"status": "no_timestamped_audio_packets"}
    first_pts = float(packets[0]["pts_time"])
    last_pts = float(packets[-1]["pts_time"])
    if first_pts < 1_000_000_000:
        return {"status": "absolute_capture_clock_unavailable", "first_pts": first_pts}
    decoded = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
        "-f", "f32le", "-ac", "1", "-ar", "48000", "pipe:1"], capture_output=True, timeout=30)
    if decoded.returncode:
        return {"status": "audio_decode_failed"}
    samples = np.frombuffer(decoded.stdout, dtype="<f4")
    starts, times, consumed = [], [], 0
    for frame in frames:
        starts.append(consumed)
        times.append(float(frame["best_effort_timestamp_time"]))
        consumed += int(frame["nb_samples"])
    if not starts or consumed != len(samples):
        return {"status": "sample_timestamps_unavailable", "decoded_samples": len(samples), "timestamped_samples": consumed}

    def sample_time(offset):
        index = bisect.bisect_right(starts, offset)-1
        return times[index]+(offset-starts[index])/48000
    rate, window_n, hop = 48000, 960, 480
    taper = np.hanning(window_n)
    reference = np.exp(-2j*np.pi*frequency*np.arange(window_n)/rate)
    threshold_amp, threshold_rms = .001, .0001
    after = after_wall_ns/1e9 if after_wall_ns is not None else -float("inf")
    until = until_wall_ns/1e9 if until_wall_ns is not None else float("inf")
    streak, first_good = 0, None
    detected = None
    before_streak, heard_before = 0, False
    observed_before_ms = 0
    max_rms = 0.0
    observed_after_ms, within_window_max_rms = 0.0, 0.0
    for offset in range(0, max(0, len(samples)-window_n+1), hop):
        block = samples[offset:offset+window_n].astype(np.float64)
        rms = float(np.sqrt(np.mean(block*block)))
        amp = float(2*abs(np.dot(block*taper, reference))/np.sum(taper))
        max_rms = max(max_rms, rms)
        good = amp >= threshold_amp and rms >= threshold_rms and amp >= .5*np.sqrt(2)*rms
        t = sample_time(offset)
        if t+window_n/rate > until:
            continue
        # Ne pas masquer les trous de l'horloge de capture en concaténant
        # artificiellement les échantillons de deux paquets éloignés.
        if abs(sample_time(offset+window_n-1)-t-(window_n-1)/rate) > .003:
            streak, before_streak = 0, 0
            continue
        if t < after:
            observed_before_ms += hop/rate*1000
            before_streak = before_streak+1 if good else 0
            heard_before = heard_before or before_streak >= 3
            continue
        observed_after_ms += hop/rate*1000
        within_window_max_rms = max(within_window_max_rms, rms)
        if good:
            if streak == 0:
                first_good = t
            streak += 1
            if streak >= 3 and detected is None:
                detected = first_good
        else:
            streak = 0
    result = {"status": "tone_detected" if detected is not None else "tone_not_detected",
        "frequency_hz": frequency, "first_packet_epoch_seconds": first_pts,
        "last_packet_epoch_seconds": last_pts, "decoded_samples": len(samples),
        "window_ms": 20, "hop_ms": 10, "required_consecutive_windows": 3,
        "amplitude_threshold": threshold_amp, "rms_threshold": threshold_rms,
        "max_rms": max_rms, "tone_present_before_selection": heard_before if observed_before_ms >= 100 else None,
        "pre_selection_audio_observed_ms": observed_before_ms,
        "post_selection_audio_observed_ms": observed_after_ms,
        "within_window_max_rms": within_window_max_rms,
        "timing_qualified": observed_before_ms >= 100 and not heard_before,
        "first_tone_window_start_epoch_seconds": detected,
        "first_tone_window_end_epoch_seconds": detected+.02 if detected is not None else None,
        "scope": "Captured PCM at host PulseAudio emulator sink; not physical speaker audio"}
    if after_wall_ns is not None and detected is not None and not heard_before and observed_before_ms >= 100:
        result["selection_to_first_tone_window_start_ms"] = (detected-after)*1000
        result["selection_to_first_tone_window_end_ms"] = (detected+.02-after)*1000
    else:
        result["selection_to_first_tone_window_start_ms"] = None
        result["selection_to_first_tone_window_end_ms"] = None
    return result


def calibrate(out):
    out.mkdir(parents=True, exist_ok=True)
    tone_path = out / "calibration-tone.wav"
    tone = (np.sin(2*np.pi*440*np.arange(48000)/48000)*4000).astype("<i2")
    with wave.open(str(tone_path), "wb") as writer:
        writer.setnchannels(2)
        writer.setsampwidth(2)
        writer.setframerate(48000)
        writer.writeframes(np.repeat(tone[:, None], 2, axis=1).tobytes())
    capture = AudioCapture(out / "host-calibration.nut", seconds=8)
    time.sleep(1)
    tone_start = time.time_ns()
    injected = subprocess.run(["paplay", "--server="+SERVER, "--device=emotion_qa", "--latency-msec=20", str(tone_path)],
        capture_output=True, timeout=10)
    time.sleep(1)
    report = {"capture": capture.stop(), "injection_returncode": injected.returncode,
              "injection_command_wall_ns": tone_start}
    if report["capture"]["status"] == "captured":
        report["tone"] = find_tone(capture.path, 440, tone_start)
        report["wrong_frequency_control"] = find_tone(capture.path, 330, tone_start)
    write_json(out / "host-calibration.json", report)
    print(json.dumps({"audio_calibration": report.get("tone", {}).get("status"),
                      "wrong_frequency_control": report.get("wrong_frequency_control", {}).get("status")}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--calibrate", type=Path, required=True)
    arguments = parser.parse_args()
    calibrate(arguments.calibrate)
