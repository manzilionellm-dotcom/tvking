"""Generate identical transitions or recompute scores for one device/build/settings group."""
import argparse
import csv
import json
import math
import random
import statistics
import sys
from pathlib import Path

def transitions():
    rng=random.Random(30112026)
    rows=[]
    for block in range(1,5):
        old=1
        seen={old}
        for step in range(1,26):
            targets=[x for x in range(1,7) if x!=old]
            if step<=5:
                targets=[x for x in targets if x not in seen]
            elif step%3==0:
                targets=[x for x in targets if abs(x-old)==1]
            new=rng.choice(targets)
            rows.append((block,step,old,new,abs(new-old)==1,(old-1)%3!=(new-1)%3,new not in seen,new in seen))
            seen.add(new)
            old=new
    return rows

def summary(file):
    rows=list(csv.DictReader(file.open()))
    ids=set()
    config=set()
    times=[]
    failures=unscorable=0
    for row in rows:
        key=(int(row["block"]),int(row["step"]))
        if key in ids or not row["evidence"].strip(): raise ValueError("duplicate or undocumented trial")
        ids.add(key)
        config.add((row["device"],row["apk"],row["settings"]))
        status=row["status"]
        if status=="success":
            t=float(row["zap_s"])
            if not math.isfinite(t) or not 0<=t<=15: raise ValueError("invalid success")
            times.append(t)
        elif status in ("timeout","wrong_channel","crash","manual"):
            failures+=1
        elif status=="capture_invalid":
            unscorable+=1
        else: raise ValueError("unknown status")
    if len(config)>1: raise ValueError("separate settings, versions and devices")
    times.sort()
    return dict(attempted=len(rows),scorable=len(times)+failures,successes=len(times),failures=failures,
                capture_invalid=unscorable,under_3s=sum(t<3 for t in times),
                median_success_s=statistics.median(times) if times else None,
                p95_success_s=times[math.ceil(.95*len(times))-1] if times else None)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--score",type=Path)
    a=p.parse_args()
    if a.score: print(json.dumps(summary(a.score),indent=2))
    else:
        w=csv.writer(sys.stdout)
        w.writerow(["block","step","from","to","adjacent","category_change","first_in_block","revisit"])
        w.writerows(transitions())
