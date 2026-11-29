"""Compare the actual visible Cast controls, the Android hit target, and the transport trace."""
from pathlib import Path
from collections import Counter
import json,re,tempfile,time
from PIL import Image
from phone_cast_return import display
from remote_controls import masks, score
from labui import PACKAGE, adb, label, tree

def snapshot(stage, target, apk, out, renderer):
    now=time.monotonic()
    from input_space import geometry
    frame=geometry()
    logical=frame["logical"]
    with tempfile.TemporaryDirectory() as folder:
        im=display(folder).convert("RGB")
    w,h=im.size
    logical_w,logical_h=logical
    projected=lambda r:(round(r[0]*w/logical_w),round(r[1]*h/logical_h),
                        round(r[2]*w/logical_w),round(r[3]*h/logical_h))
    parse=lambda n:tuple(int(s) for s in re.findall(r"-?\d+",n.get("bounds","")))
    target_box=parse(target)
    x=(target_box[0]+target_box[2])//2;y=(target_box[1]+target_box[3])//2
    from film_visible_stop import foreground_evidence
    indicators=foreground_evidence()
    focused=any(indicators.values()) if indicators else None
    nodes=[n for n in tree().iter("node") if n.get("package")==PACKAGE]
    visible=[]
    texts=[]
    for n in nodes:
        r=parse(n)
        if len(r)!=4:continue
        text=label(n).strip()
        # Only store fixed fixture/player terms. Device addresses and URLs are excluded.
        tokens=[str(k) for k in ("streaming to","playback continues","TV","LAB Renderer","LABMOVIE","Tracks","Play","Pause","Stop","Resume","Cast","Record","Next") if k.casefold() in text.casefold()]
        if tokens:texts.append(dict(tokens=tokens,bounds=r))
        if r[0]<=x<r[2] and r[1]<=y<r[3]:
            visible.append(dict(widget=n.get("class"),clickable=n.get("clickable"),enabled=n.get("enabled"),bounds=r,tokens=tokens))
    p=projected(target_box)
    refs=masks(apk)
    scores=score(im,p,refs)
    statuses=Counter(e.get("action") for e in renderer.events if e["event"]=="soap")
    # In release this screen contains original fixture artwork. Save only the Cast card,
    # cropping away system status/identifiers and the navigation footer.
    card=(round(w*.04),round(h*.24),round(w*.96),round(h*.80))
    im.crop(card).save(out/(stage+'-card.png'))
    expanded=(max(0,p[0]-(p[2]-p[0])*2),max(0,p[1]-8),min(w,p[2]+(p[2]-p[0])*2),min(h,p[3]+8))
    im.crop(expanded).save(out/(stage+'-controls.png'))
    im.crop(p).save(out/(stage+'-target.png'))
    with (out/'stop-overlay.jsonl').open('a') as stream:
        stream.write(json.dumps(dict(stage=stage,at=now,focused=focused,focus_indicators=indicators,screen_pixels=[w,h],input_frame=frame,
            target_logical=target_box,target_on_composed_image=p,point_logical=[x,y],
            signed_material_glyph_scores=scores,target_nodes=visible,screen_labels=texts,
            tcp_source_slots=len(renderer.active),soap_counts=statuses,card_crop=card,controls_crop=expanded))+"\n")

