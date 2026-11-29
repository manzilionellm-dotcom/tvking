"""Dispatch the visible phone Play button and check either authored channel independently."""
import re
import subprocess
import tempfile
import time
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageOps
from media_fixture import witness
from remote_controls import masks
from labui import PACKAGE, adb


def display(folder):
    for old in Path(folder).glob("*.png"):
        old.unlink()
    capture = subprocess.run(["adb","emu","screenrecord","screenshot",folder],capture_output=True,timeout=7)
    deadline=time.monotonic()+1.4
    while time.monotonic()<deadline and not capture.returncode and b"KO" not in capture.stdout:
        for path in Path(folder).glob("*.png"):
            try:
                with Image.open(path) as image:
                    return image.convert("RGB")
            except OSError:
                pass
        time.sleep(.04)
    raise RuntimeError("Emulator display unavailable")


def foreground():
    state=adb("shell","dumpsys","window")
    return re.search(r"mCurrentFocus=[^\n]*"+re.escape(PACKAGE)+"/",state) is not None


def play_icon(image, icon):
    # Le bouton mobile est un glyphe blanc libre dans le centre du lecteur.
    w,h=image.size
    small=image.resize((300,round(h*300/w)))
    sw,sh=small.size; src=small.load()
    mask=Image.new("L",small.size); px=mask.load()
    left,right=round(.34*sw),round(.66*sw)
    top,bottom=round(.20*sh),round(.80*sh)
    for y in range(top,bottom):
        for x in range(left,right):
            rgb=src[x,y]
            if min(rgb)>175 and max(rgb)-min(rgb)<45:
                px[x,y]=255
    best=None
    for y in range(top,bottom):
        for x in range(left,right):
            if px[x,y]!=255:
                continue
            # Chaque composante garde ses propres limites et son propre masque.
            ImageDraw.floodfill(mask,(x,y),128)
            component=mask.point(lambda v:255 if v==128 else 0)
            bb=component.getbbox()
            ImageDraw.floodfill(mask,(x,y),0)
            if not bb:
                continue
            bw,bh=bb[2]-bb[0],bb[3]-bb[1]
            if not (10<=bw<=90 and 12<=bh<=95 and .55 < bw/bh < 1.5):
                continue
            tile=component.crop(bb).resize((32,32)).point(lambda v:255 if v>128 else 0)
            iou=sum(ImageChops.darker(tile,icon).getdata())/max(1,sum(ImageChops.lighter(tile,icon).getdata()))
            if iou>=.83 and (best is None or iou>best[0]):
                best=(iou, round((bb[0]+bb[2])*w/(2*sw)),round((bb[1]+bb[3])*h/(2*sh)))
    return best


def exercise(apk, renderer, out, name, expected, log):
    template=masks(apk)["play"]; tapped=False
    with tempfile.TemporaryDirectory() as folder:
        before=time.monotonic(); revealed=False; last=None
        log("local-return-begin",mode=name,expected=expected,active_slots=len(renderer.active))
        while time.monotonic()-before<16:
            im=display(folder)
            button=play_icon(im,template)
            if button and foreground():
                confidence,x,y=button
                im.save(out/f"phone-play-{name}.png")
                log("local-play-touch",mode=name,method="visible signed Material play_arrow_rounded",
                    iou=round(confidence,3),point=[x,y],focused=True)
                start=time.monotonic();adb("shell","input","tap",str(x),str(y));tapped=True;break
            if not revealed and time.monotonic()-before>1 and foreground():
                # Un toucher hors des commandes centrales révèle leur barre.
                w,h=im.size
                adb("shell","input","tap",str(round(.36*w)),str(round(.45*h)));revealed=True
            time.sleep(.13)
        if not tapped:
            im=display(folder);im.save(out/f"before-doubletap-{name}.png")
            if not foreground():return {"ok": False,"cause": "player not foreground"}
            w,h=im.size;x,y=round(.49*w),round(.49*h)
            log("local-play-touch",mode=name,method="phone centre double-tap wired to togglePlayPause",point=[x,y])
            start=time.monotonic();adb("shell",f"input tap {x} {y}; input tap {x} {y}")
        until=start+30
        while time.monotonic()<until:
            im=display(folder); m=witness(im)
            if not m:
                last=None
                continue
            if last is not None and m[0]==last[0] and 0 < (m[1]-last[1])%256 <= 126:
                im.save(out/f"phone-return-{name}.png")
                opens=[e["letter"] for e in renderer.events if e["event"]=="slot-open"
                       and e["actor"]=="phone" and e["t"]>=start]
                return {"ok":True,"letter":m[0],"requested_last":expected,"correct":m[0]==expected,
                        "frames":[last[1],m[1]],"elapsed_ms":round(1000*(time.monotonic()-start)),
                        "server_phone_open":opens,"visible_button_tapped":tapped}
            last=m
        return {"ok": False,"requested_last":expected,"last_marker":last,"visible_button_tapped":tapped,
                "new_source_requests":[[e["event"],e.get("actor"),e.get("letter")] for e in renderer.events
                                       if e["t"]>=start and e["event"] in ("slot-open","slot-close","slot-refused")]}
