"""Measure the synthetic channel pilot at the emulator's host playback sink."""
import csv
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path
import numpy as np
from interval_probe import sample

def run(adb,out):
    evidence=out/"audio-output"
    evidence.mkdir(exist_ok=True)
    source=os.environ["BENCH_MONITOR"]
    # Confirm the target actually advances on this explicitly configured sink before issuing a cut.
    first,_=sample(adb,timeout=25);second,_=sample(adb,timeout=25)
    first,second=first["marker"],second["marker"]
    if not(first and second and first["channel"]==second["channel"] and second["frame"]>first["frame"]):
        (evidence/"precondition.json").write_text(json.dumps({"moving_source":False}));return
    ch=first["channel"];wave=evidence/"guest-output.flac"
    before=time.monotonic_ns()
    raw_file=evidence/"sink.s16le"
    with raw_file.open("wb") as stream:
        rec=subprocess.Popen(["parec","--raw","--device="+source,"--rate=16000","--channels=1",
                              "--format=s16le","--latency-msec=20"],stdout=stream)
    digital=None
    if os.environ.get("BENCH_EMULATOR_AUDIO")=="1":
        digital=subprocess.Popen(["/usr/bin/python3",str(Path(__file__).with_name("emulator_audio.py")),
                                  str(evidence/"digital.s16le"),"--duration","65"])
    time.sleep(9)
    with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:18224/cut/15",method="POST"),timeout=4) as ack:
        if ack.status!=202:raise RuntimeError("cut unavailable")
    witnesses=[]
    while rec.poll() is None:
        try:
            obs,_=sample(adb,timeout=12);witnesses.append(obs)
        except subprocess.SubprocessError: pass
        if time.monotonic_ns()-before>=65e9:
            rec.terminate()
            break
        time.sleep(.5)
    rec.wait(timeout=15)
    if digital is not None:
        status=digital.wait(timeout=15)
        (evidence/"digital-status.json").write_text(json.dumps({"returncode":status}))
    if raw_file.stat().st_size < 16000*2:
        raise RuntimeError("no complete second of sink output")
    subprocess.run(["ffmpeg","-v","error","-y","-f","s16le","-ar","16000","-ac","1","-i",
                    str(raw_file),"-c:a","flac",str(wave)],check=True)
    raw_file.unlink()
    raw=subprocess.check_output(["ffmpeg","-v","error","-i",str(wave),"-f","f32le","-ac","1","-ar","16000","-"])
    pcm=np.frombuffer(raw,dtype="<f4")
    with (evidence/"pilot-windows.csv").open("w") as f:
        writer=csv.writer(f);writer.writerow(["window_start_s","peak_hz","rms","energy_fraction_in_pilot"])
        for i in range(0,len(pcm)-1599,1600):
            x=pcm[i:i+1600];energy=np.abs(np.fft.rfft(x*np.hanning(len(x))))**2
            hz=400+100*ch;k=hz//10;power=energy[1:].sum()
            writer.writerow([i/16000,(1+energy[1:].argmax())*10,float(np.sqrt(np.mean(x*x))),
                             float(energy[max(0,k-2):k+3].sum()/power) if power else 0])
    (evidence/"metadata.json").write_text(json.dumps(dict(channel=ch,host_record_launch_ns=before,screen_samples=witnesses,
                                  duration_s=len(pcm)/16000,sample_rate=16000,window_s=.1,
                                  timestamp_origin="first captured sink sample; host startup latency uncalibrated"),indent=2))
