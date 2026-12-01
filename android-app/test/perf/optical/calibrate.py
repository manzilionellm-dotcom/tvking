import json
import sys
from pathlib import Path
from source import produce
from observe import analyze

root=Path(sys.argv[1])
root.mkdir(parents=True,exist_ok=True)
results={}
for name, target in [("silent-freeze",1),("audio-only",1),("wrong-channel",1),("transition",2)]:
    produce(root,1,name)
    press=0.4 if name=="transition" else 0
    r=analyze(root/(name+".mp4"),target,press,15,root/(name+"-frames.csv"))
    results[name]=r
    if "freeze" in name or name=="audio-only":
        assert len(r["holds"])==1 and abs(r["holds"][0]["duration_s"]-2)<.041, r
        assert (r["holds"][0]["target_tone_fraction"]>.9)==(name=="audio-only"), r
    elif name=="wrong-channel":
        assert r["channels_seen"]==[2] and r["zap_s"] is None, r
    else:
        assert abs(r["zap_s"]-.6)<.041 and abs(r["audio"]["first_target_tone_pts_s"]-1)<.041, r
# Press while the requested channel is already frozen. A stale copy must not
# become the candidate onset just because its pixels were recently sampled.
stale=analyze(root/"audio-only.mp4",1,2.4,15,root/"stale-at-press-frames.csv")
assert stale["first_moving_target_pts_s"]==4.0,stale
results["stale-at-press"]=stale
(root/"calibration.json").write_text(json.dumps(results,indent=2)+"\n")
print("4 fixtures and stale-frame control passed")
