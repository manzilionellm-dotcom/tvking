"""One point of interruption, monotonic clocks, independent screen samples, no manual recovery."""
import json
import os
import time
import urllib.request
from interval_probe import sample

def run(adb,out):
    ledger=[]
    for rep in range(1,6):
        for planned in ((15,) if os.environ.get("BENCH_CATCHUP")=="1" else (5,15,60)):
            until=time.monotonic()+max(0,int(os.environ.get("BENCH_BASELINE_WAIT_S","0")))
            baseline=[]
            a,_=sample(adb,timeout=25)
            while True:
                b,_=sample(adb,timeout=25)
                baseline.append([a,b])
                if (a["marker"] and b["marker"] and a["marker"]["channel"]==b["marker"]["channel"]
                    and b["marker"]["frame"]>a["marker"]["frame"]):
                    break
                if time.monotonic()>=until:
                    (out/f"outage-baseline-{rep}-{planned}.json").write_text(json.dumps(baseline,indent=2))
                    print("outage precondition unavailable",rep,planned,flush=True)
                    return
                a=b
                time.sleep(.15)
            target=b["marker"]["channel"]
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:18224/cut/{planned}",method="POST"),timeout=4) as answer:
                if answer.status!=202: raise RuntimeError("cut was not accepted")
            start=time.monotonic_ns()
            item=dict(repetition=rep,planned_s=planned,target=target,post_ack_ns=start,pre=[a,b],samples=[],result="unconfirmed")
            ledger.append(item)
            # The gate's two definitive timestamps are also saved by the workflow.
            after=[]
            until=time.monotonic()+planned+120
            while time.monotonic()<until:
                obs,_=sample(adb)
                item["samples"].append(obs)
                m=obs["marker"]
                if obs["begin_ns"]>=start+planned*1e9 and m and m["channel"]==target:
                    if not after or after[-1]["marker"]["frame"]<m["frame"]:
                        after.append(obs)
                    if len(after)>=3:
                        item["result"]="post_restore_motion_without_input"
                        item["first_post_ns"]=after[0]["end_ns"]
                        break
                elif obs["begin_ns"]>=start+planned*1e9:
                    after=[]
                time.sleep(.25)
            if item["result"]=="post_restore_motion_without_input" and os.environ.get("BENCH_CATCHUP")=="1":
                item["late_samples"]=[]
                for checkpoint in (30,120):
                    deadline=start/1e9+planned+checkpoint
                    while time.monotonic()<deadline: time.sleep(min(2,deadline-time.monotonic()))
                    for _ in range(3):
                        later,_=sample(adb,timeout=25)
                        item["late_samples"].append(dict(checkpoint_s=checkpoint,**later))
            (out/"outage-trials.json").write_text(json.dumps(ledger,indent=2))
            print("network trial",rep,planned,item["result"],flush=True)
            if item["result"]=="unconfirmed": return
            time.sleep(3)
