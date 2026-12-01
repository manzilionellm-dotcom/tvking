"""List optical holds, missing intervals and independently sampled live age for each bout."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path


def describe(summary_path):
    summary = json.loads(summary_path.read_text())
    rows_by_block = defaultdict(list)
    with summary_path.with_name("raw-frames.csv").open() as stream:
        for row in csv.DictReader(stream):
            rows_by_block[int(row["block"])].append((float(row["capture_pts_s"]), row["frame"]))
    origin = summary_path.parent
    while origin.parent != origin and not list(origin.glob("source-clock-*.csv")):
        origin = origin.parent
    source = origin / f"source-clock-{summary['target']}.csv"
    clocks = {}
    if source.is_file():
        with source.open() as stream:
            clocks = {int(r["frame"]): float(r["source_monotonic_s"]) for r in csv.DictReader(stream)}
    result = []
    end_of_prior_call = summary["start_host_s"]
    for block in summary["blocks"]:
        number = block["block"]
        begin = block["record_call_begin_s"]
        end = block["record_call_end_s"]
        document = dict(block=number, record_host_interval_s=[begin, end],
                        between_capture_calls_s=max(0, begin - end_of_prior_call),
                        frame_intervals_unreadable_or_sparse=[], optical_holds=[])
        end_of_prior_call = end
        frames = rows_by_block[number]
        document["decoded_frame_rows"] = len(frames)
        document["covered_s"] = 0.0
        start = None
        for (t, a), (u, b) in zip(frames, frames[1:]):
            dt = u - t
            qualifies = a and b and 0 < dt <= .24
            if qualifies:
                document["covered_s"] += dt
            else:
                gaps = document["frame_intervals_unreadable_or_sparse"]
                if gaps and gaps[-1][1] == t:
                    gaps[-1][1] = u
                else:
                    gaps.append([t, u])
            if qualifies and a == b:
                if start is None:
                    start = t
            elif start is not None:
                if t - start >= .24:
                    document["optical_holds"].append(dict(pts_start_s=start, pts_end_s=t,
                                                          lost_s=t-start-.04, frame=int(a)))
                start = None
        if start is not None:
            t, frame = frames[-1]
            if t - start >= .24:
                document["optical_holds"].append(dict(pts_start_s=start, pts_end_s=t,
                                                      lost_s=t-start-.04, frame=int(frame)))
        document["covered_s"] = round(document["covered_s"], 6)
        document["uncovered_in_call_s"] = round(max(0, end - begin - document["covered_s"]), 6)
        sample = block.get("independent_screen_sample") or {}
        marker = sample.get("marker") or {}
        frame_id = marker.get("frame")
        if marker.get("channel") == summary["target"] and frame_id in clocks:
            document["independent_image"] = dict(frame=frame_id,
                time_in_bout_s=[sample[k] / 1e9 - summary["start_host_s"] for k in ("begin_ns","end_ns")],
                source_age_s=[sample[k] / 1e9 - clocks[frame_id] for k in ("begin_ns","end_ns")])
        result.append(document)
    return dict(audio="not captured", elapsed_s=summary["elapsed_s"],
                complete_90min=summary["elapsed_s"] >= 5398, blocks=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    args = parser.parse_args()
    print(json.dumps(describe(args.summary), indent=2))
