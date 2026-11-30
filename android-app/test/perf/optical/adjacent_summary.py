"""Recompute adjacent-channel zap intervals for one run from its frame CSVs."""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median


def score(directory, trial, recovered):
    name = f"b{trial['block']}-s{trial['step']:02}"
    result = {"trial": name, "status": trial["status"]}
    rows = list(csv.DictReader((directory / f"{name}-frames.csv").open()))
    source = recovered.get(name, {})
    offset = source.get("offset_s") or trial.get("offset_s")
    if not offset:
        result["status"] = "clock_unqualified"
        return result
    lo, hi = trial["press_lo_s"], trial["press_hi_s"]
    target = str(trial["target"])
    previous = str(trial["previous"])
    pts = [float(row["capture_pts_s"]) for row in rows]
    if not any(row["channel"] == previous and p + offset[1] < lo for p, row in zip(pts, rows)):
        result["status"] = "baseline_unqualified"
        return result
    if any(row["channel"] == target and p + offset[1] < lo for p, row in zip(pts, rows)):
        result["status"] = "target_preexisting"
        return result
    earliest = next((i for i, row in enumerate(rows) if row["channel"] == target), None)
    if earliest is None:
        result["status"] = "unconfirmed_target"
        return result
    for i in range(earliest, len(rows) - 2):
        seq = rows[i:i + 3]
        if pts[i] + offset[0] < hi or pts[i + 2] - pts[i] > .22:
            continue
        if not all(row["channel"] == target and float(row["cell_px"] or 0) >= 12 for row in seq):
            continue
        frames = [int(row["frame"]) for row in seq]
        if not frames[0] < frames[1] < frames[2]:
            continue
        result.update(status="bounded_success", frames=frames,
                      lower_s=max(0, pts[max(0, earliest - 1)] + offset[0] - hi),
                      upper_s=max(0, pts[i] + offset[1] - lo))
        return result
    result["status"] = "motion_unqualified"
    return result


def summarize(base, run):
    trials = []
    for path in sorted(base.glob(f"run-{run}-*/adjacent/trials.json")):
        recovery = path.with_name("offline-clock-rescore.json")
        recovered = {r["trial"]: r for r in json.loads(recovery.read_text())} if recovery.exists() else {}
        for trial in json.loads(path.read_text()):
            trials.append(dict(artifact=path.parent.parent.name, **score(path.parent, trial, recovered)))
    valid = [r for r in trials if r["status"] == "bounded_success"]
    within = [r for r in valid if r["upper_s"] <= 15]
    p95 = math.ceil(.95 * len(within)) - 1
    return dict(attempts=len(trials), qualified=len(valid), confirmed_by_15s=len(within), under_3=sum(r["upper_s"] < 3 for r in valid),
                above_3=sum(r["lower_s"] >= 3 for r in valid),
                median_s=[median(r[k] for r in within) for k in ("lower_s", "upper_s")] if within else None,
                p95_s=[sorted(r[k] for r in within)[p95] for k in ("lower_s", "upper_s")] if within else None,
                trials=trials)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("run", type=int)
    args = parser.parse_args()
    print(json.dumps(summarize(args.evidence, args.run), indent=2))
