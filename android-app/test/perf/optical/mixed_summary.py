"""Re-read visible programme selection, allowing a portrait video pane or landscape playback."""
import csv
import json
import sys
from pathlib import Path


def summarize(path):
    report=[]
    for trial in json.loads(path.read_text()):
        key=f"b{trial['block']}-s{trial['step']:02}"
        rows=list(csv.DictReader((path.parent/(key+'-frames.csv')).open()))
        target=str(trial['target'])
        observations=[i for i,r in enumerate(rows) if r['channel']==target]
        item=dict(trial=key,target=int(target),visible_target_frames=len(observations),
                  distinct_target_frames=len({rows[i]['frame'] for i in observations}))
        report.append(item)
        if not observations or not trial.get('offset_s'):
            item['status']='unconfirmed_target_or_clock'
            continue
        lo,hi=trial['press_lo_s'],trial['press_hi_s']
        lower,upper=trial['offset_s']
        times=[float(row['capture_pts_s']) for row in rows]
        pre=[i for i,t in enumerate(times) if t+upper<lo]
        if not pre or any(rows[i]['channel']==target for i in pre):
            item['status']='missing_pre_input_capture_or_target_preexisting'
            continue
        item['status']='motion_unqualified'
        for i in observations:
            group=rows[i:i+3]
            if len(group)<3 or not all(r['channel']==target for r in group):
                continue
            frames=[int(r['frame']) for r in group]
            if times[i]+lower<hi or times[i+2]-times[i]>.22 or not frames[0]<frames[1]<frames[2]:
                continue
            item.update(status='bounded_motion', lower_s=max(0,times[max(0,observations[0]-1)]+lower-hi),
                        upper_s=max(0,times[i]+upper-lo), marker_width_px=42*float(group[0]['cell_px']),
                        confirmed_frames=frames)
            break
    return report


if __name__=='__main__':
    print(json.dumps(summarize(Path(sys.argv[1])),indent=2))
