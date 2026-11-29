"""Locate the LAB's actual local Cast button and uniquely named software renderer."""
import csv
import io
import re
import subprocess
import time
from xml.etree.ElementTree import Element

RECEIVER = re.compile(r"\b7\s*MOTION\s+LAB\s+Renderer\b", re.I)
CAST = re.compile(r"Send to a TV|Casting.*manage|Envoyer.*télé|Diffusion.*gérer", re.I)
LOCAL = re.compile(r"Lab[0Oo]{2,}[0-9a-z]*", re.I)

def button(x, y):
    return Element("node", bounds=f"[{x-1},{y-1}][{x+1},{y+1}]")

def ocr_receiver(rows, size):
    lines = {}
    for row in rows:
        word = row.get("text","").strip()
        if not word or not row.get("conf") or float(row["conf"]) < 45:
            continue
        key=tuple(row[k] for k in ("block_num","par_num","line_num"))
        lines.setdefault(key,[]).append(row)
    hit=[]
    for words in lines.values():
        if not RECEIVER.search(" ".join(row["text"] for row in words)):
            continue
        left=min(int(r["left"]) for r in words);top=min(int(r["top"]) for r in words)
        right=max(int(r["left"])+int(r["width"]) for r in words)
        bottom=max(int(r["top"])+int(r["height"]) for r in words)
        if top>size[1]*.38 and bottom<size[1]*.99 and 0<=left<right<=size[0]:
            hit.append(((left+right)//2,(top+bottom)//2))
    return hit[0] if len(hit)==1 else None

def open_receiver(out, log, mode):
    from cast_glyph import find
    from input_space import logical_image
    from labui import PACKAGE,adb,tap,label
    from optical_remote import fast_nodes,ocr
    from phone_cast_return import foreground
    from poster_probe import screen
    deadline=time.monotonic()+75
    opened=None
    last_reveal=-10
    found_at=None
    while time.monotonic()<deadline:
        if not foreground():
            time.sleep(.2);continue
        im=logical_image(screen())
        nodes=[n for n in fast_nodes() if n.get("package")==PACKAGE and n.get("enabled")=="true"]
        matches=[n for n in nodes if RECEIVER.search(label(n)) and n.get("bounds") and
                 int(re.findall(r"-?\d+",n.get("bounds"))[1])>im.height*.38]
        if len(matches)==1:
            log("picker-confirmed",mode=mode,method="fresh named receiver node",bounds=matches[0].get("bounds"))
            return matches[0]
        # OCR the rendered row independently of Android's accessibility parser.
        buf=io.BytesIO();im.save(buf,format="PNG")
        rec=subprocess.run(["tesseract","stdin","stdout","--psm","11","tsv"],input=buf.getvalue(),capture_output=True,timeout=5)
        hit=ocr_receiver(csv.DictReader(io.StringIO(rec.stdout.decode(errors="replace")),delimiter="\t"),im.size)
        if hit:
            if found_at is not None and abs(hit[0]-found_at[0])<8 and abs(hit[1]-found_at[1])<8:
                log("picker-confirmed",mode=mode,method="same named receiver on two optical captures",point=hit)
                return button(*hit)
            found_at=hit;continue
        found_at=None
        sheet=any(re.search(r"Nearby devices|No receiver|Aucun récepteur|Refresh|Actualiser",label(n),re.I) for n in nodes)
        if opened and (sheet or time.monotonic()-opened<12):
            time.sleep(.15);continue
        target=next((n for n in nodes if CAST.search(label(n)) and n.get("bounds")),None)
        if target is None:
            target,score=find(im)
            if target is not None and score<.72:target=None
        if target is not None:
            tap(target);opened=time.monotonic()
            log("picker-cast-touch",mode=mode,method="current local Cast control",bounds=target.get("bounds"))
            continue
        # Reveal only on a positively identified local channel, away from Play.
        if time.monotonic()-last_reveal>=5 and LOCAL.search(ocr(im)):
            adb("shell","input","tap",str(round(.36*im.width)),str(round(.45*im.height)))
            last_reveal=time.monotonic()
    im.save(out/"unconfirmed-picker.png")
    raise RuntimeError("Named software receiver unavailable in the current foreground view")
