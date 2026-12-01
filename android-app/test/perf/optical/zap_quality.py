"""Summarize simultaneously timestamped guest audio/video and an expanded adjacent-zap sample."""
import csv
import json
import os
import subprocess
from pathlib import Path
import numpy as np
from track_capture import track
from handset_probe import begin, campaign, result, out, save
from avd_smoke import adb


def capture_quality():
    if result["sdk"] >= 30:
        file = out/"guest-output.mkv"
        with (out/"guest-output.log").open("wb") as log:
            run = subprocess.run(["scrcpy","--no-window","--no-control","--no-playback","--audio-codec=flac","--max-size=960",
                                  "--video-bit-rate=6M","--time-limit=20","--record="+str(file)],
                                 stdout=log,stderr=subprocess.STDOUT,timeout=55,
                                 env={**os.environ,"SDL_VIDEODRIVER":"dummy","SDL_AUDIODRIVER":"dummy"})
        if run.returncode or not file.is_file():
            result["quality"] = {"status":"guest mux capture unavailable","returncode":run.returncode}
            return
    else:
        file = out/"guest-output.mp4"
        adb("shell","screenrecord","--size","960x540","--time-limit","20","/sdcard/quality.mp4",timeout=40)
        adb("pull","/sdcard/quality.mp4",str(file),timeout=30)
    by_frame = out/"guest-frames.csv"
    track(file,by_frame)
    tracks = subprocess.check_output(["ffprobe","-v","error","-show_entries",
                                      "stream=codec_type,codec_name,width,height,sample_rate,channels,start_time",
                                      "-of","json",str(file)])
    rows = list(csv.DictReader(by_frame.open()))
    if len(rows)<2:
        result["quality"] = {"status":"no decodable video frames"}
        return
    covered = 0.
    lost = 0.
    holds = []
    still = None
    ids = set()
    wrong = set()
    for previous, current in zip(rows,rows[1:]):
        t = float(previous["capture_pts_s"])
        u = float(current["capture_pts_s"])
        valid = previous["channel"]=="1" and current["channel"]=="1" and 0<u-t<=.24
        if current["channel"] == "1":
            ids.add(current["frame"])
        elif current["channel"]:
            wrong.add(current["channel"])
        if valid:
            covered+=u-t
        if valid and previous["frame"]==current["frame"]:
            if still is None: still=t
        elif still is not None:
            if t-still>=.24:
                holds.append(t-still)
                lost+=t-still-.04
            still=None
    last = float(rows[-1]["capture_pts_s"])
    if still is not None and last-still>=.24:
        holds.append(last-still)
        lost+=last-still-.04
    audio=subprocess.run(["ffmpeg","-v","error","-i",str(file),"-vn","-ac","1","-ar","16000","-f","s16le","-"],
                         capture_output=True, timeout=30)
    raw=np.frombuffer(audio.stdout,dtype="<i2")
    n=1600
    hits=0
    for i in range(len(raw)//n):
        samples=raw[i*n:(i+1)*n].astype(float)
        peaks=np.abs(np.fft.rfft(samples*np.hanning(n)))
        hits+=int(abs(int(np.argmax(peaks))*10-500)<=10 and np.max(np.abs(samples))>40)
    elapsed=last-float(rows[0]["capture_pts_s"])
    result["quality"]={"elapsed_s":round(elapsed,3),"video_covered_s":round(covered,3),
        "distinct_source_frames":len(ids),"wrong_channels":sorted(wrong),"holds_240ms_or_longer":len(holds),
        "lost_s_in_covered_intervals":round(lost,3),"expected_audio_100ms_windows":hits,
        "decoded_audio_100ms_windows":len(raw)//n,"file_streams":json.loads(tracks)["streams"]}


def start():
    begin()
    if os.environ.get("QUALITY_CAPTURE")=="true":
        try:
            capture_quality()
        except (ValueError,RuntimeError,subprocess.SubprocessError,OSError) as exc:
            result["quality"]={"status":"invalid capture","reason":str(exc)[:160]}
        save()


try:
    campaign(start, requested=int(os.environ["BENCH_ZAPS"]), cut_durations=())
except Exception as error:
    result["driver_error"]=str(error)[:250]
    raise
finally:
    save()
