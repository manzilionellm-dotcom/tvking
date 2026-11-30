"""Recompute optical coverage and recovery counts from collected workflow artifacts."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median

def read(path):
    return json.loads(path.read_text())
def lines(path):
    return [json.loads(row) for row in path.read_text().splitlines() if row.strip()]
def recoveries(path):
    root=path.parent
    while not (root/"gate.jsonl").exists() and not (root/"zuno-gate.jsonl").exists():
        root=root.parent
        if root==root.parent: raise ValueError("gate file missing")
    ledger=lines(root/("gate.jsonl" if (root/"gate.jsonl").exists() else "zuno-gate.jsonl"))
    restored=[entry for entry in ledger if entry["state"]=="restored"]
    blocks=[entry for entry in ledger if entry["state"]=="blocked"]
    clocks={}
    for file in root.glob("source-clock-*.csv"):
        with file.open() as stream:
            for row in csv.DictReader(stream):
                clocks[int(row["channel"]),int(row["frame"])]=float(row["source_monotonic_s"])
    rows=[]
    for trial in read(path):
        start=trial["post_ack_ns"];planned=trial["planned_s"]
        choices=[v for v in blocks if v["planned_s"]==planned and 0<=start-v["monotonic_ns"]<=2e9]
        if len(choices)!=1: raise ValueError("trial does not uniquely match measured gate")
        cut=choices[0]["monotonic_ns"]
        restore=next(v["monotonic_ns"] for v in restored if v["planned_s"]==planned and v["monotonic_ns"]>cut)
        target=trial["target"]
        def valid(o):return o["marker"] and o["marker"]["channel"]==target
        def advancing(observed):
            return len(observed)>=2 and all(valid(i) for i in observed) and all(b["marker"]["frame"]>a["marker"]["frame"] for a,b in zip(observed,observed[1:]))
        pre=trial["pre"]
        pre_ok=advancing(pre) and pre[-1]["end_ns"]<=cut
        samples=trial["samples"]
        good=[]
        for o in samples:
            if o["begin_ns"]<restore: continue
            if not valid(o):good=[];continue
            if not good or o["marker"]["frame"]>good[-1]["marker"]["frame"]:good.append(o)
            if len(good)>=3: break
        confirmed=pre_ok and len(good)>=3 and advancing(good)
        during=[o for o in samples if o["begin_ns"]>=cut and o["end_ns"]<=restore]
        seen=[o["marker"]["frame"] if valid(o) else None for o in during]
        item=dict(duration_s=planned,repetition=trial["repetition"],gate_actual_s=round((restore-cut)/1e9,3),
                  before_motion=pre_ok,post_motion_without_input=confirmed,during_samples=len(seen),
                  during_unreadable=sum(i is None for i in seen),during_repeated_pairs=sum(a is not None and a==b for a,b in zip(seen,seen[1:])))
        # A buffered frame can still be displayed on the first observation after restore.
        # Only use a later, newly advancing observation to estimate recovery from a witnessed hold.
        if item["during_repeated_pairs"] and seen and seen[-1] is not None:
            frozen=seen[-1]
            last_still=restore
            first_advance=None
            for obs in samples:
                if obs["begin_ns"]<restore or not valid(obs):continue
                fid=obs["marker"]["frame"]
                if fid==frozen and first_advance is None:
                    last_still=max(last_still,obs["begin_ns"])
                elif fid>frozen:
                    if first_advance is None:first_advance=obs
                    elif fid>first_advance["marker"]["frame"]:
                        item["fresh_motion_first_seen_range_s"]=[round((last_still-restore)/1e9,3),round((first_advance["end_ns"]-restore)/1e9,3)]
                        orig=clocks.get((target,first_advance["marker"]["frame"]))
                        if orig is not None:item["fresh_source_age_range_s"]=[round(first_advance[k]/1e9-orig,3) for k in ("begin_ns","end_ns")]
                        break
        if confirmed:
            o=good[0];item["first_post_screen_observed_by_s"]=round((o["end_ns"]-restore)/1e9,3)
            for label,obs in [("before",pre[-1]),("post",o),("last",good[-1])]:
                source=clocks.get((target,obs["marker"]["frame"]))
                if source is not None:
                    item[label+"_source_age_range_s"]=[round(obs[key]/1e9-source,3) for key in ("begin_ns","end_ns")]
        for checkpoint in (30,120):
            late=[o for o in trial.get("late_samples",[]) if o["checkpoint_s"]==checkpoint and o["begin_ns"]>=restore]
            if not late:continue
            ages=[]
            for o in late:
                if not valid(o):continue
                origin=clocks.get((target,o["marker"]["frame"]))
                if origin is not None:
                    ages.append(dict(frame=o["marker"]["frame"],
                                elapsed_since_restore_s=[round((o[k]-restore)/1e9,3) for k in ("begin_ns","end_ns")],
                                source_age_s=[round(o[k]/1e9-origin,3) for k in ("begin_ns","end_ns")]))
            item[f"at_{checkpoint}s"]=dict(advancing=advancing(late),observations=ages)
        rows.append(item)
    return rows

def playback(path):
    logged=read(path)
    totals={k:0 for k in ("observed_s","unscorable_within_clips_s","frozen_s","freezes")}
    # Count only intervals with same numbered image verified at both endpoints.
    # An interval ending on a different frame does not demonstrate a hold until that endpoint.
    by_block={}
    with path.with_name("raw-frames.csv").open() as stream:
        for r in csv.DictReader(stream):
            by_block.setdefault(int(r["block"]),[]).append((float(r["capture_pts_s"]),r["frame"]))
    for frames in by_block.values():
        hold=0
        for (t,a),(u,b) in zip(frames,frames[1:]):
            dt=u-t
            qualified=bool(a and b and 0<dt<=.24)
            totals["observed_s" if qualified else "unscorable_within_clips_s"]+=max(0,dt)
            if qualified and a==b: hold+=dt
            else:
                if hold>=.24: totals["freezes"]+=1;totals["frozen_s"]+=max(0,hold-.04)
                hold=0
        if hold>=.24: totals["freezes"]+=1;totals["frozen_s"]+=max(0,hold-.04)
    observed=totals["observed_s"]
    elapsed=logged.get("elapsed_s",0)
    return dict(elapsed_s=round(elapsed,3),complete_90min=logged.get("complete_90min",False),
                blocks=len(logged["blocks"]),optically_uncovered_host_s=round(max(0,elapsed-observed),3),
                freeze_seconds_per_observed_hour=round(totals["frozen_s"]*3600/observed,3) if observed else None,
                **{k:round(v,3) for k,v in totals.items()})
def compile_results(base):
    results={}
    for path in sorted(base.rglob("outage-trials.json")):
        results[str(path.relative_to(base))]=recoveries(path)
    for path in sorted(base.rglob("endurance/summary.json")):
        results[str(path.relative_to(base))]=playback(path)
    for path in sorted(base.rglob("startup-trials.json")):
        rows=read(path)
        groups={}
        for mode in ("cold","warm"):
            trials=[r for r in rows if r["mode"]==mode];ok=[r for r in trials if r["status"]=="visible"]
            groups[mode]=dict(attempts=len(trials),successes=len(ok),median_first_channel_observed_by_s=round(median([r["first_source_observed_by_s"] for r in ok]),3) if ok else None)
        results[str(path.relative_to(base))]=groups
    for path in sorted([*base.rglob("mixed/trials.json"),*base.rglob("adjacent/trials.json")]):
        rows=read(path)
        results[str(path.relative_to(base))]=[dict((k,r.get(k)) for k in ("block","step","status","lower_s","upper_s")) for r in rows]
    return results
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("evidence",type=Path)
    args=p.parse_args()
    print(json.dumps(compile_results(args.evidence),indent=2,ensure_ascii=False))
