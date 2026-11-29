"""Independently verify the focused Android player's controls when UiAutomation loses its tree."""
import io
import re
import socket
import subprocess
from xml.etree import ElementTree as ET

REMOTE = re.compile(r"7\s*MOTION\s+LAB\s+Renderer|Playback continues on the TV|streaming to|lecture continue|diffusion sur", re.I)
TOOLS = re.compile(r"\b(?:Tracks|Pistes|Fit|REC|Audio|Screen|Écran)\b", re.I)


def fast_nodes():
    """One bounded snapshot. Never start a competing instrumentation or block a timed optical capture."""
    try:
        with socket.create_connection(("127.0.0.1",18431),.8) as sock:
            sock.settimeout(1.5)
            sock.sendall(b"SNAPSHOT\n")
            with sock.makefile("rb") as raw:
                return list(ET.parse(raw).getroot().iter("node"))
    except (OSError, ET.ParseError):
        return []


def ocr(image):
    raw = io.BytesIO()
    image.save(raw, format="PNG")
    try:
        run = subprocess.run(["tesseract","stdin","stdout","-l","eng","--psm","11"],
                             input=raw.getvalue(), capture_output=True, timeout=4)
        return run.stdout.decode(errors="replace") if run.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def local_controls_visible(image):
    # Both the independent local toolbar and the channel name must appear, with no Cast-remote title.
    text = ocr(image)
    return (not REMOTE.search(text) and re.search(r"Lab[0Oo]{2,}\w*", text, re.I) is not None
            and len({word.casefold() for word in TOOLS.findall(text)}) >= 3)


def four_glyphs(scores):
    if len(scores) != 4 or any(not row for row in scores):
        return False
    for i, names, threshold in [(0, ("previous",), .66), (1,("pause","play"),.74),
                                (2,("stop",),.78), (3,("next",),.66)]:
        best=max(scores[i],key=scores[i].get)
        if best not in names or scores[i][best] < threshold:
            return False
    return True


def current_control(action, boxes, templates, log):
    from input_space import geometry, logical_image
    from labui import PACKAGE
    from phone_cast_return import foreground
    from poster_probe import screen
    from remote_controls import score
    if action == "next" and boxes is None:
        # Anchors from the same APK, same AVD portrait layout. No action is authorized until all
        # four glyphs and the remote title are found afresh on two successive independent captures.
        w,h=geometry()["logical"]
        if w >= h:
            return None
        boxes=tuple((round(a*w/720),round(758*h/1280),round((a+116)*w/720),round(874*h/1280))
                    for a in (68,224,380,536))
    if len(boxes or ()) != 4 or not foreground():
        return None
    # Reference rectangles locate candidates only. OCR, focus and all four glyphs must independently pass.
    for renew in range(2):
        image = logical_image(screen())
        if any(not(0 <= a < c <= image.width and 0 <= b < d <= image.height) for a,b,c,d in boxes):
            return None
        scores = [score(image,box,templates) for box in boxes]
        if not four_glyphs(scores):
            return None
        if renew == 0 and not REMOTE.search(ocr(image)):
            return None
    if not foreground():
        return None
    index=2 if action=="stop" else 3
    log("remote-control",action=action,method="two fresh four-glyph rows and recognized remote title",
        button_count=4,index=index,row=boxes,
        previous_iou=round(scores[0]["previous"],3),center_iou=round(max(scores[1].values()),3),
        stop_iou=round(scores[2]["stop"],3),next_iou=round(scores[3]["next"],3))
    a,b,c,d=boxes[index]
    return ET.Element("node",{"package":PACKAGE,"bounds":f"[{a},{b}][{c},{d}]"}),boxes
