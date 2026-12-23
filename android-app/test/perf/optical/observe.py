"""Decode the target from an external recording. --press is a timestamp in this recording."""
import argparse
import csv
import json
import subprocess
import zlib
from pathlib import Path

import numpy as np


def marker(row):
    # Camera or screen crop must put the four corners of the visible video in
    # their original aspect ratio. A checksum rejects unrecognized images.
    y = row.reshape(360, 640)
    samples = [np.median(y[258:280, 30+i*14:36+i*14]) for i in range(42)]
    black, white = samples[:2]
    if white - black < 80:
        return None
    bits = "".join(str(int(v > (white + black) / 2)) for v in samples[2:])
    payload = int(bits, 2).to_bytes(5, "big")
    if not 1 <= payload[0] <= 6 or (zlib.crc32(payload[:4]) & 255) != payload[4]:
        return None
    return payload[0], int.from_bytes(payload[1:4], "big")


def audio_pilot(path, expected, press, end):
    info = subprocess.check_output(["ffprobe","-v","error","-select_streams","a:0","-show_entries",
                                    "stream=start_time","-of","json",str(path)])
    tracks = json.loads(info)["streams"]
    if not tracks:
        return {"available": False}, []
    base = float(tracks[0].get("start_time", 0))
    sr, length = 8000, 320
    template = np.exp(-2j*np.pi*(400+expected*100)*np.arange(length)/sr)
    cmd = ["ffmpeg","-v","error","-i",str(path),"-vn","-ac","1","-ar",str(sr),"-f","s16le","-"]
    intervals = []
    first = None
    with subprocess.Popen(cmd,stdout=subprocess.PIPE) as proc:
        index = 0
        while raw := proc.stdout.read(length * 2):
            if len(raw) != length * 2:
                break
            pcm = np.frombuffer(raw, dtype="<i2") / 32768
            amplitude = 2*abs(pcm @ template)/length
            t = base + index * length/sr
            if amplitude > 0.013 and amplitude**2 > np.mean(pcm**2):
                intervals.append(t)
                if first is None and press <= t < end:
                    first = t
            index += 1
        if proc.wait():
            raise RuntimeError("audio decode failed")
    return {"available": True, "window_s": length/sr, "first_target_tone_pts_s": first}, intervals


def analyze(path, expected, press, timeout, out, crop=None):
    cmd = ["ffprobe","-v","error","-select_streams","v:0","-show_frames","-show_entries",
           "frame=best_effort_timestamp_time","-of","csv=p=0",str(path)]
    filters = ([f"crop={crop}"] if crop else []) + ["scale=640:360","format=gray"]
    decode = ["ffmpeg","-v","error","-i",str(path),"-map","0:v:0","-vf",",".join(filters),
              "-vsync","0","-f","rawvideo","-"]
    end = press + timeout
    audio, tones = audio_pilot(path, expected, press, end)
    tone_set = np.array(tones)
    freezes, seen = [], set()
    good = bad = unknown = 0
    onset = last = first_at = last_pts = None
    history = []
    excluded_frame = None
    def finish_hold(stop):
        if last is None or stop - first_at < 0.24:
            return
        start = first_at + 1/25
        pilot = tone_set[(tone_set >= start) & (tone_set < stop)]
        freezes.append({"from_s":round(start,5),"until_s":round(stop,5),
                        "duration_s":round(stop-start,5),"target_tone_fraction":round(min(1,len(pilot)*0.04/(stop-start)),3)})
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,text=True) as pts, subprocess.Popen(decode,stdout=subprocess.PIPE) as vid, out.open("w") as file:
        writer = csv.writer(file)
        writer.writerow(["capture_pts_s","channel","frame"])
        for line in pts.stdout:
            field = line.strip().split(",")[0]
            if not field:
                continue
            t = float(field)
            raw = vid.stdout.read(640*360)
            if len(raw) != 640*360:
                raise ValueError("timestamp/frame count mismatch")
            value = marker(np.frombuffer(raw,dtype=np.uint8))
            writer.writerow([t,*(value or ("",""))])
            if value != last:
                finish_hold(t)
                first_at, last = t, value
            if value is None:
                unknown += 1
                history.clear()
            else:
                seen.add(value[0])
                if value[0] != expected:
                    bad += 1
                    history.clear()
                else:
                    good += 1
                    if onset is None and press <= t <= end:
                        if history and t-history[-1][0] > .12:
                            excluded_frame = history[-1][1]
                            history.clear()
                        if history and value[1] < history[-1][1]:
                            history.clear()
                        if value[1] != excluded_frame and (not history or value[1] > history[-1][1]):
                            history.append((t,value[1]))
                            if len(history) >= 3 and history[-1][0]-history[-3][0] <= .20:
                                onset = history[-3][0]
            last_pts=t
        if last_pts is not None:
            finish_hold(last_pts)
        if vid.stdout.read(1) or vid.wait() or pts.wait():
            raise RuntimeError("timestamp/decode mismatch")
    return {"press_pts_s":press,"target":expected,"timeout_s":timeout,"first_moving_target_pts_s":onset,
            "zap_s":None if onset is None else round(onset-press,6),"channels_seen":sorted(seen),
            "correct_frames":good,"wrong_frames":bad,"unrecognized_frames":unknown,"holds":freezes,"audio":audio}


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("video",type=Path)
    p.add_argument("--target",required=True,type=int)
    p.add_argument("--press",required=True,type=float)
    p.add_argument("--timeout",default=15,type=float)
    p.add_argument("--crop",help="video rectangle w:h:x:y in the input recording")
    p.add_argument("--frames",required=True,type=Path)
    a=p.parse_args()
    print(json.dumps(analyze(a.video,a.target,a.press,a.timeout,a.frames,a.crop),indent=2))
