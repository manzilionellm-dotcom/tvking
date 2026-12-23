"""Externally timed emulator pilot. Conserve capture/input brackets on one host clock."""
import io
import json
import time
from PIL import Image
from locate import locate

def sample(adb,timeout=8):
    begin=time.monotonic_ns()
    shot=adb("exec-out","screencap","-p",timeout=timeout)
    end=time.monotonic_ns()
    return dict(begin_ns=begin,end_ns=end,marker=locate(Image.open(io.BytesIO(shot)))),shot

def run(adb,out,first=1,second=3):
    records=[]
    for i in range(1,101):
        old,target=(first,second) if i%2 else (second,first)
        previous,_=sample(adb)
        if not previous["marker"] or previous["marker"]["channel"]!=old:
            break
        start=time.monotonic_ns()
        adb("shell","input","keyevent","KEYCODE_DPAD_DOWN" if i%2 else "KEYCODE_DPAD_UP")
        sent=time.monotonic_ns()
        raw=dict(trial=i,previous=previous,target=target,press_lo_ns=start,press_hi_ns=sent,samples=[],status="unconfirmed")
        records.append(raw)
        last_wrong=sent
        candidate=[]
        while time.monotonic_ns()<start+15_000_000_000:
            obs,shot=sample(adb)
            raw["samples"].append(obs)
            fix=obs["marker"]
            if not fix or fix["channel"]!=target:
                if fix and fix["channel"]!=target:
                    last_wrong=obs["begin_ns"]
                candidate=[]
                continue
            if candidate and fix["frame"]<candidate[-1]["marker"]["frame"]: candidate=[]
            if not candidate or fix["frame"]>candidate[-1]["marker"]["frame"]:
                candidate.append(obs)
                if len(candidate)==1 and i<=3: (out/f"target-{i:03}.png").write_bytes(shot)
            if len(candidate)>=3:
                # A long stalled first frame followed by two moving frames is not
                # evidence that playback was already advancing at the first one.
                if candidate[-1]["end_ns"]-candidate[0]["begin_ns"]>2_000_000_000:
                    candidate=candidate[-2:]
                    continue
                raw["lower_s"]=max(0,(last_wrong-sent)/1e9)
                raw["upper_s"]=(candidate[0]["end_ns"]-start)/1e9
                raw["candidate_frame"]=candidate[0]["marker"]["frame"]
                raw["status"]="bounded" if raw["upper_s"]<=15 else "unconfirmed"
                break
        (out/"bounded-zaps.json").write_text(json.dumps(records,indent=2))
        if raw["status"]!="bounded": break
    print("qualified adjacent trials",sum(r["status"]=="bounded" for r in records),"attempts",len(records),flush=True)
