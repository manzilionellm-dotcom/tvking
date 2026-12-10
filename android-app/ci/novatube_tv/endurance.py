#!/usr/bin/env python3
"""Seventy-two wall-clock minutes, sampled composited marker and live HLS sequence."""
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.request import Request, urlopen

from PIL import Image

from channel_failure_benchmark import PORT, PlaybackUI, fixture, launch, read_marker

PACKAGE = "com.sevenmotion.novatube.tv.qa"
EXPECTED = "e7214f948ea98dce732696cadeedcbc393c5ded015524e6b690ee21a03a655fc"
DURATION = 72 * 60
INTERVAL = 15


def origin_sequence():
    with urlopen(Request(f"http://127.0.0.1:{PORT}/A/index.m3u8", headers={"X-QA-Origin-Witness":"1"}),timeout=4) as reply:
        segments = re.findall(rb"^segment(\d+)\.ts\s*$",reply.read(),re.M)
    return int(segments[-1]) if segments else None


def sample(ui, started, evidence, lock):
    row = {"t": round(time.monotonic()-started, 3)}
    try:
        row["origin_segment"] = origin_sequence()
    except (ValueError, OSError):
        row["origin_segment"] = None
    with lock:
        row["client_segment"] = evidence.get("latest_A_segment_served")
        row["served_count"] = evidence["delivered"]["A"]
    try:
        raw = ui.adb("exec-out","screencap","-p",binary=True,timeout=6)
        with Image.open(io.BytesIO(raw)) as im:
            row["channel"], row["frame"] = read_marker(im)
    except (ValueError,OSError,subprocess.SubprocessError) as err:
        row.update(channel=None, frame=None, capture_error=type(err).__name__)
    row["end_t"] = round(time.monotonic()-started, 3)
    return row


def results(rows, elapsed):
    recognized=[r for r in rows if r["channel"]=="A" and r["origin_segment"] is not None and r["client_segment"] is not None]
    gaps = [b["end_t"]-a["end_t"] for a,b in zip(recognized,recognized[1:])]
    if recognized:
        gaps += [recognized[0]["t"],elapsed-recognized[-1]["end_t"]]
    repeated=[]
    previous=None
    for row in rows:
        if row["channel"]!="A" or row["origin_segment"] is None:
            previous=None
            continue
        if previous is not None and previous["frame"]==row["frame"] and previous["origin_segment"]<row["origin_segment"]:
            if row["end_t"]-previous["end_t"]<=2*INTERVAL+5:
                repeated.append({"start_s":previous["end_t"],"end_s":row["end_t"],"frame":row["frame"]})
        previous=row
    late=[r for r in recognized if r["t"]>58*60]
    old_window=[r for r in recognized if 56*60<=r["t"]<=60*60]
    late_motion = len(late)>=2 and len({r["frame"] for r in late})>1
    late_requests = len(late)>=2 and late[-1]["client_segment"]>late[0]["client_segment"] and late[-1]["origin_segment"]>late[0]["origin_segment"]
    wrong=[r["end_t"] for r in rows if r["channel"] and r["channel"]!="A"]
    enough = (elapsed>=DURATION and len(rows)>=DURATION//INTERVAL and len(recognized)>=len(rows)*.95 and bool(gaps) and
              max(gaps)<=2*INTERVAL+10 and len(old_window)>=12 and late_motion and late_requests)
    verdict = "observed_stall_or_channel_change" if repeated or wrong else ("passed_sampled_endurance" if enough else "insufficient_observations")
    return {"verdict":verdict,"elapsed_s":round(elapsed,3),"samples":len(rows),"valid_samples":len(recognized),
            "coverage_percent":round(100*len(recognized)/len(rows),2) if rows else 0,"valid_samples_56_to_60_min":len(old_window),
            "max_observation_gap_s":round(max(gaps),3) if gaps else None,"same_frame_with_advancing_origin":repeated,
            "wrong_channel_seen_s":wrong,"after_58_minutes":{"valid_samples":len(late),"frame_advanced":late_motion,"client_and_origin_segments_advanced":late_requests},
            "first_valid":recognized[0] if recognized else None,"last_valid":recognized[-1] if recognized else None}


def main():
    out = Path(sys.argv[1]) / "endurance-72min"
    out.mkdir(parents=True,exist_ok=True)
    ui=PlaybackUI(out,os.environ.get("ANDROID_SERIAL","emulator-5580"),package=PACKAGE)
    report={"duration_target_s":DURATION,"sample_period_s":INTERVAL,"case":"Synthetic uninterrupted MPEG-TS HLS channel A; no remote input after first motion"}
    rows=[]
    try:
        apk=ui.adb("shell","pm","path",PACKAGE).strip().splitlines()
        assert len(apk)==1 and apk[0].startswith("package:"), "Expected one QA APK"
        report["apk_sha256"]=ui.adb("shell","sha256sum",apk[0][len("package:"):]).split()[0]
        if report["apk_sha256"]!=EXPECTED:
            raise RuntimeError("Unexpected APK digest")
        report["api"]=ui.adb("shell","getprop","ro.build.version.sdk").strip()
        report["ram_kib"]=int(ui.adb("shell","cat","/proc/meminfo").splitlines()[0].split()[1])
        ui.adb("reverse",f"tcp:{PORT}",f"tcp:{PORT}")
        with fixture() as (evidence,lock):
            opening=launch(ui,0,evidence,lock,report)
            if opening["motion_upper_s"] is None:
                raise RuntimeError("No verified moving A before the timed session")
            report["opening"]=opening
            start=time.monotonic()
            with (out/"observations.ndjson").open("w",buffering=1) as log:
                for index in range(DURATION//INTERVAL+1):
                    time.sleep(max(0,start+index*INTERVAL-time.monotonic()))
                    row=sample(ui,start,evidence,lock)
                    rows.append(row)
                    log.write(json.dumps(row)+"\n")
                    if index%20==0 or index in (231,232,233):
                        print("endurance "+json.dumps(row),flush=True)
            report["summary"]=results(rows,time.monotonic()-start)
            if report["summary"]["verdict"]!="passed_sampled_endurance":
                raise RuntimeError(report["summary"]["verdict"])
    except Exception as exc:
        report["error"]=str(exc)
        raise
    finally:
        (out/"endurance.json").write_text(json.dumps(report,indent=2)+"\n")
        subprocess.run(["adb","-s",ui.serial,"reverse","--remove",f"tcp:{PORT}"],check=False)
    print(json.dumps(report["summary"]),flush=True)


if __name__=="__main__":
    main()
