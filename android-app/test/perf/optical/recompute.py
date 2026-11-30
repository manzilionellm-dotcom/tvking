"""Recompute the reported screen gaps and frame ages from the delivered pilot data."""
import csv
import json
from pathlib import Path
from statistics import median

root=Path(__file__).with_name("evidence")
p=root/"pilot6"
confirmed=json.loads((p/"visual-lower-bounds.json").read_text())
gaps=[]
lower=[]
for item in confirmed:
    rows=list(csv.DictReader((p/(Path(item["clip"]).stem+"-frames.csv")).open()))
    target=str(item["target"])
    start=next(i for i,row in enumerate(rows) if row["channel"]=="")
    end=next(i for i,row in enumerate(rows) if row["channel"]==target)
    assert len({int(row["frame"]) for row in rows[end:end+5] if row["channel"]==target})>=3
    # The companion PNG is the displayed label for the *new* channel while still loading.
    label=item["known_response_frame_index"]
    assert start<=label<end
    lower.append(round(float(rows[end-1]["capture_pts_s"])-float(rows[label]["capture_pts_s"]),3))
    gaps.append(round(float(rows[end]["capture_pts_s"])-float(rows[start]["capture_pts_s"]),3))
events=json.loads((p/"emulator-events.json").read_text())
requests=[json.loads(line) for line in (p/"zuno-provider.jsonl").read_text().splitlines()]
request_intervals=[]
for command in (e for e in events if e["event"]=="channel command"):
    target=command["target"]
    lo,hi=command["host_before_ns"],command["host_after_ns"]
    first=next(e["monotonic_ns"] for e in requests if e["path"]==f"/media/{target}/live.m3u8" and e["monotonic_ns"]>=lo)
    request_intervals.append([round((first-hi)/1e9,3),round((first-lo)/1e9,3)])
source_cadence={}
for ch in (1,3):
    with (p/f"source-clock-{ch}.csv").open() as stream: stamps=[float(r["source_monotonic_s"]) for r in csv.DictReader(stream)]
    deltas=[(b-a)*1000 for a,b in zip(stamps,stamps[1:])]
    source_cadence[ch]=dict(frames=len(stamps),median_step_ms=round(median(deltas),1),max_step_ms=round(max(deltas),1))
ages=[]
p=root/"pilot7"
trial=json.loads((p/"bounded-zaps.json").read_text())[0]
for capture in [trial["previous"],*trial["samples"]]:
    marker=capture["marker"]
    if not marker: continue
    clocks={int(r["frame"]):float(r["source_monotonic_s"]) for r in csv.DictReader((p/f"source-clock-{marker['channel']}.csv").open())}
    origin=clocks[marker["frame"]]
    ages.append([marker["channel"],marker["frame"],round(capture["begin_ns"]/1e9-origin,3),round(capture["end_ns"]/1e9-origin,3)])
preview=[]
for name in ("pilot6","pilot7"):
    rows=list(csv.DictReader((root/name/"first-channel-screen-frames.csv").open()))
    start=next(i for i,r in enumerate(rows) if not r["channel"])
    end=next(i for i,r in enumerate(rows[start:],start) if r["channel"]=="1" and float(r["cell_px"])>12)
    assert any(r["channel"]=="1" and float(r["cell_px"])<12 for r in rows[:start])
    assert len({r["frame"] for r in rows[end:end+6] if r["channel"]=="1"})>=3
    preview.append(round(float(rows[end]["capture_pts_s"])-float(rows[start]["capture_pts_s"]),3))
print(json.dumps(dict(completed_visible_zaps=len(lower),sub3_verified=sum(v<3 for v in lower) if all(v>=3 for v in lower) else None,
                      conservative_minimum_zap_s=lower,missing_marker_gap_s=gaps,median_missing_marker_gap_s=median(gaps),
                      preview_to_fullscreen_missing_marker_gap_s=preview,frame_age_interval_s=ages,first_playlist_request_interval_s=request_intervals,source_cadence=source_cadence),indent=2))
