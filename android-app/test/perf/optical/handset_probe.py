"""Measure visible channel motion, media age and captured audio on disposable phone AVDs."""
import csv
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import numpy as np
from avd_smoke import adb, find, tap, route_witness
from interval_probe import sample

out = Path(os.environ["BENCH_EVIDENCE"])
media = Path(os.environ["OPTICAL_MEDIA"])
out.mkdir(parents=True, exist_ok=True)
result = {"sdk": int(adb("shell", "getprop", "ro.build.version.sdk").strip()), "package": os.environ["BENCH_PACKAGE"],
          "sha256": os.environ["APK_SHA256"], "zaps": [], "cuts": []}


def save():
    (out / "phone-result.json").write_text(json.dumps(result, indent=2))
    print("SCORE", json.dumps(result, separators=(",",":")), flush=True)


def marker():
    try:
        observation, image = sample(adb, timeout=16)
    except subprocess.SubprocessError:
        return {"begin_ns": time.monotonic_ns(), "end_ns": time.monotonic_ns(), "marker": None}, None
    return observation, image


def moving(channel, seconds, after_frame=-1, archive=None):
    until = time.monotonic() + seconds
    observations = []
    streak = []
    last_wrong = None
    latest_blank = None
    while time.monotonic() < until:
        obs, pixels = marker()
        observations.append(obs)
        if archive and archive in ("zap-1","zap-2","swipe-1","swipe-2") and pixels:
            snapshots=out/(archive+"-observations")
            snapshots.mkdir(exist_ok=True)
            (snapshots/f"{len(observations):03}.png").write_bytes(pixels)
        m = obs["marker"]
        if not m or m["channel"] != channel or m["frame"] <= after_frame:
            if m and m["channel"] != channel:
                last_wrong = obs["begin_ns"]
            elif m is None and pixels and archive and archive.startswith(("zap-","swipe-")):
                # A nearly black centre is incompatible with the coloured test programme
                # in full-screen. Keep the final excluded screenshot for independent review.
                import io
                from PIL import Image
                plane=Image.open(io.BytesIO(pixels)).convert("RGB")
                width,height=plane.size
                centre=np.asarray(plane.crop((width//5,height//3,4*width//5,2*height//3)).resize((80,45)))
                black_fraction=float(np.mean(np.max(centre,axis=2)<=22))
                obs["central_black_fraction"]=round(black_fraction,4)
                if black_fraction>=.985:
                    last_wrong=obs["begin_ns"]
                    latest_blank=pixels
            streak = []
            continue
        if streak and m["frame"] < streak[-1]["marker"]["frame"]:
            streak = []
        if not streak or m["frame"] > streak[-1]["marker"]["frame"]:
            streak.append(obs)
        if len(streak) >= 3:
            if archive and pixels:
                (out / (archive + ".png")).write_bytes(pixels)
                if latest_blank is not None:
                    (out/(archive+"-excluded-black.png")).write_bytes(latest_blank)
            return streak[-3:], last_wrong, observations
    return [], last_wrong, observations


def source_age(obs):
    m = obs["marker"]
    clock = media / str(m["channel"]) / "live-clock.csv"
    with clock.open() as file:
        for record in csv.DictReader(file):
            if record["frame"] == str(m["frame"]):
                source_ns = float(record["source_monotonic_s"]) * 1e9
                return [round((obs["begin_ns"] - source_ns) / 1e9, 3), round((obs["end_ns"] - source_ns) / 1e9, 3)]


def score_output_audio(channel):
    """Remote-submix guest media output on API 30+. A matching tone proves the app emitted audio."""
    if result["sdk"] < 30:
        return {"status": "guest_capture_requires_api_30"}
    path = out / "guest-audio.flac"
    log = out / "audio-record.txt"
    with log.open("wb") as file:
        completed = subprocess.run(["scrcpy", "--no-window", "--no-video", "--no-control", "--no-playback",
                                    "--audio-codec=flac", "--time-limit=15", "--record=" + str(path)],
                                   stdout=file, stderr=subprocess.STDOUT, timeout=55,
                                   env={**os.environ,"SDL_VIDEODRIVER":"dummy","SDL_AUDIODRIVER":"dummy"})
    if completed.returncode or not path.is_file():
        return {"status": "capture_unavailable", "returncode": completed.returncode}
    decode = subprocess.run(["ffmpeg","-v","error","-i",str(path),"-vn","-ac","1","-ar","16000","-f","s16le","-"],
                            capture_output=True, timeout=40)
    raw = np.frombuffer(decode.stdout, dtype="<i2")
    n = 1600
    hits = 0
    windows = len(raw)//n
    for start in range(0,windows*n,n):
        values = raw[start:start+n].astype(float)
        spectrum = np.abs(np.fft.rfft(values*np.hanning(n)))
        peak = int(np.argmax(spectrum))*10
        hits += int(abs(peak-(400+channel*100)) <= 10 and np.max(np.abs(values)) > 40)
    return {"status": "expected_tone_present" if hits else "expected_tone_unconfirmed",
            "decoded_s":round(len(raw)/16000,3),"matching_100ms_windows":hits,"windows":windows,"expected_hz":400+channel*100}


def begin():
    from mobile_features import clipboard
    route_witness()
    try:
        clipboard()
    except Exception as error:
        result["clipboard_driver_error"] = str(error)[:200]
    # The independent claim about auto-import comes from the untouched first-use artifact.
    initial, _, _ = moving(1, 10)
    if not initial:
        try:
            tap(find(r"(?:^|\n)(?:live(?: tv)?|direct)(?:\n|$)", 18))
        except RuntimeError:
            pass
        try:
            tap(find(r"bench\s*00001", 18))
        except RuntimeError:
            pass
        initial, _, _ = moving(1, 18)
    if not initial:
        # Keep the onboarding outcome separate. Seed only the disposable AVD when needed.
        from seed_avd import seed
        seed()
        route_witness()
        adb("shell","am","start","-W","-n",result["package"]+"/com.example.tv_king.MainActivity",timeout=60)
        try:
            tap(find(r"(?:^|\n)(?:live(?: tv)?|direct)(?:\n|$)", 25))
        except RuntimeError:
            pass
        tap(find(r"bench\s*00001", 22))
        initial, _, _ = moving(1, 20)
        result["catalogue_seeded_for_playback"] = True
    if initial and initial[-1]["marker"]["cell_px"] < 12:
        try:
            tap(find(r"bench\s*00001",10))
            initial, _, _ = moving(1, 20)
        except RuntimeError:
            pass
    if not initial:
        raise RuntimeError("CH01 motion not qualified")
    result["initial_marker"] = initial[-1]["marker"]
    result["initial_age_s"] = source_age(initial[-1])


def zap_sequence(ch,count,mode,ledger):
    from PIL import Image
    import io
    pixels=adb("exec-out","screencap","-p",timeout=30)
    width,height=Image.open(io.BytesIO(pixels)).size
    for trial in range(1,count+1):
        target = 3 if ch == 1 else 1
        before, _, _ = moving(ch, 12)
        if not before:
            break
        lo = time.monotonic_ns()
        if mode=="swipe":
            start_y,end_y = (.74,.28) if target == 3 else (.28,.74)
            adb("shell","input","swipe",str(round(width*.65)),str(round(height*start_y)),
                str(round(width*.65)),str(round(height*end_y)),"140")
        elif mode=="channel-key":
            adb("shell","input","keyevent","KEYCODE_CHANNEL_UP" if target==3 else "KEYCODE_CHANNEL_DOWN")
        elif mode=="channel-number":
            adb("shell","input","keyevent","KEYCODE_2" if target==3 else "KEYCODE_1")
            adb("shell","input","keyevent","KEYCODE_ENTER")
        else:
            adb("shell","input","keyevent","KEYCODE_DPAD_DOWN" if target == 3 else "KEYCODE_DPAD_UP")
        hi = time.monotonic_ns()
        streak, old, sequence = moving(target,24,archive=f"{mode}-{trial}")
        (out/f"{mode}-{trial}.json").write_text(json.dumps(sequence))
        record = {"n":trial,"from":ch,"target":target,"press_ns":[lo,hi],"status":"unconfirmed"}
        if streak:
            # Positive upper bound on the first *observed* advancing target. Previous decoded
            # wrong-channel image yields a lower bound on the final transition to this target.
            record.update(status="bounded",lower_s=round(max(0,(old-hi)/1e9),3) if old else 0,
                          upper_s=round((streak[0]["end_ns"]-lo)/1e9,3), age_s=source_age(streak[-1]))
            ch = target
        result[ledger].append(record)
        save()
        if not streak:
            break
    return ch


def campaign(start_playback=begin, requested=8, cut_durations=(5,15,60)):
    start_playback()
    ch = 1
    try:
        result["output_audio"] = score_output_audio(ch)
    except (OSError,ValueError,subprocess.SubprocessError) as error:
        result["output_audio"] = {"status":"capture_unavailable", "reason":str(error)[:180]}
    save()
    primary=os.environ.get("BENCH_SELECTION_MODE","zap")
    result["selection_mode"]=primary
    ch=zap_sequence(ch,requested,primary,"zaps")
    if primary=="channel-key" and not any(r["status"]=="bounded" for r in result["zaps"]):
        result["channel_number_trials"]=[]
        ch=zap_sequence(ch,requested,"channel-number","channel_number_trials")
    touch_count=int(os.environ.get("BENCH_TOUCH_ZAPS","0"))
    if touch_count:
        result["touch_zaps"]=[]
        ch=zap_sequence(ch,touch_count,"swipe","touch_zaps")
    # Observe before/after the gate's actual restore event. No post-cut input is sent.
    for duration in cut_durations:
        start,_,_ = moving(ch,15)
        if not start:
            break
        frame_before = start[-1]["marker"]["frame"]
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:18224/cut/{duration}",method="POST"),timeout=5) as response:
            if response.status != 202:
                raise RuntimeError("cut refused")
        last = frame_before
        while True:
            obs,_ = marker()
            m = obs["marker"]
            if m and m["channel"] == ch:
                last = max(last,m["frame"])
            events = [json.loads(line) for line in (media/"network.jsonl").read_text().splitlines()]
            if events[-1]["state"]=="restored":
                restore_ns=events[-1]["monotonic_ns"]
                break
        recovered,_,sequence = moving(ch,45,after_frame=last,archive=f"cut-{duration}")
        (out/f"cut-{duration}.json").write_text(json.dumps(sequence))
        item = {"duration":duration,"status":"unconfirmed", "age_before_s":source_age(start[-1]),
                "frame_before":start[-1]["marker"]["frame"], "restore_host_ns":restore_ns}
        if recovered:
            item.update(status="motion_resumed", upper_s=round((recovered[0]["end_ns"]-restore_ns)/1e9,3),
                        age_s=source_age(recovered[-1]))
            if duration == 15:
                until = restore_ns / 1e9 + 120
                if time.monotonic()<until:
                    time.sleep(until-time.monotonic())
                at120,_,_ = moving(ch,12)
                if at120:
                    item["age_at_120_s"]=source_age(at120[0])
        result["cuts"].append(item)
        save()
        if not recovered:
            break

if __name__ == "__main__":
    try:
        campaign()
    except Exception as error:
        result["driver_error"] = str(error)[:300]
        save()
        raise
    finally:
        save()
