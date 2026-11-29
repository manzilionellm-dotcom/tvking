"""Observe a named, independently installed Gallery reading a public recording."""
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from PIL import Image, ImageDraw
from media_fixture import witness

GALLERY = "org.fossify.gallery"
ACTION = "android.intent.action.VIEW"


def shell(*args):
    result = subprocess.run(["adb", "shell", *args], capture_output=True, text=True, timeout=15)
    return result.stdout.strip()


def foreground():
    report = shell("dumpsys", "activity", "activities")
    found = re.search(r"(?:topResumedActivity|mResumedActivity)[^\n]*?\s([\w.]+/[\w.$]+)", report)
    return found.group(1) if found else None


def preview_play(image):
    # La galerie ouvre le fichier en pause. Détecter son triangle blanc central,
    # distinct du texte blanc de la mire, avant tout toucher.
    w,h=image.size
    white=image.convert("RGB").crop((w//2-w//12,h//2-h//15,w//2+w//12,h//2+h//15))
    ox,oy=w//2-w//12,h//2-h//15
    mask=Image.new("L",white.size)
    mask.putdata([255 if min(rgb)>205 and max(rgb)-min(rgb)<35 else 0 for rgb in white.getdata()])
    pixels=mask.load(); found=[]
    for y in range(mask.height):
        for x in range(mask.width):
            if pixels[x,y]!=255: continue
            ImageDraw.floodfill(mask,(x,y),128)
            shape=mask.point(lambda v:255 if v==128 else 0)
            bb=shape.getbbox()
            ImageDraw.floodfill(mask,(x,y),0)
            if not bb: continue
            bw,bh=bb[2]-bb[0],bb[3]-bb[1]
            if not (.019*w<bw<.075*w and .022*w<bh<.085*w and .53<bw/bh<1.4):continue
            a,b,c,d=bb
            widths=[sum(bool(shape.getpixel((v,min(d-1,b+int(t*bh))))) for v in range(a,c)) for t in (.16,.5,.84)]
            cx,cy=ox+(a+c)//2,oy+(b+d)//2
            if widths[1] >= 1.3*max(widths[0],widths[2]) and abs(cx-w/2)<.025*w and abs(cy-h/2)<.04*h:
                found.append((abs(cx-w/2)+abs(cy-h/2),cx,cy))
    if found:
        _,x,y=min(found)
        return x,y
    return None


def public_view(row, dest, letter):
    if letter not in ("A","B"):
        return {"ok":False,"reason":"recorded programme not identified in file"}
    uri = f"content://media/external/video/media/{row}"
    intent = ["-a", ACTION, "-d", uri, "-t", "video/mp4"]
    handlers = shell("cmd", "package", "query-activities", "--components", *intent)
    candidates = [line.strip() for line in handlers.splitlines()
                  if re.fullmatch(r'[\w.]+/[\w.$]+', line.strip())]
    player = next((c for c in candidates if c.startswith(GALLERY + "/")), None)
    if not player:
        return {"ok": False, "reason": "gallery-viewer-absent", "candidates": candidates}
    shell("am", "force-stop", GALLERY)
    # Start asynchronously. Reporting the launch must not consume the short clip.
    since = time.monotonic()
    launch = shell("am", "start", "--grant-read-uri-permission", "-n", player, *intent)
    previous = None
    button_touch = None
    handled = []
    checked = 0.0
    reopened = False
    stable_samples = 0
    first = None
    marks = []
    last_activity = None
    path = dest / f"gallery-{row}.png"
    with tempfile.TemporaryDirectory() as directory:
        shot = None
        for _ in range(120):
            if time.monotonic() - since > 22 + min(2,len(handled))*12 + (14 if reopened else 0):
                break
            if shot is not None:
                shot.unlink(missing_ok=True)
            result = subprocess.run(["adb", "emu", "screenrecord", "screenshot", directory],
                                    capture_output=True, timeout=5)
            deadline = time.monotonic() + 1.5
            shot = next(Path(directory).glob("*.png"), None)
            while shot is None and time.monotonic() < deadline:
                time.sleep(.04)
                shot = next(Path(directory).glob("*.png"), None)
            if result.returncode != 0 or b"KO" in result.stdout or shot is None:
                continue
            with Image.open(shot) as image:
                if time.monotonic() - checked > 3.5 and len(handled) < 2:
                    from android_dialog import named_not_responding
                    try:
                        correction = named_not_responding(image)
                    except (OSError, subprocess.SubprocessError):
                        correction = None
                    checked = time.monotonic()
                    if correction:
                        name, (x,y) = correction
                        shutil.copyfile(shot, dest/f"gallery-{row}-dialog-{len(handled)}.png")
                        shell("input", "tap",str(x),str(y))
                        handled.append(name)
                        continue
                play = preview_play(image) if button_touch is None else None
                marker = witness(image)
                # Some Android viewers rotate their playback independently of the phone.
                if marker is None:
                    marker = witness(image.transpose(Image.Transpose.ROTATE_90))
                if marker is None:
                    marker = witness(image.transpose(Image.Transpose.ROTATE_270))
            last_activity = foreground()
            if (not reopened and time.monotonic()-since>6 and last_activity and
                last_activity.split("/")[0] in ("com.google.android.apps.nexuslauncher","com.android.launcher3")):
                shell("am", "start", "--grant-read-uri-permission", "-n", player, *intent)
                reopened=True
                continue
            if marker and marker[0] == letter and last_activity and last_activity.startswith(GALLERY + "/"):
                elapsed = round((time.monotonic() - since)*1000)
                if first is None:
                    first = elapsed
                marks.append([marker[1], elapsed])
                if marker[1] == previous:
                    stable_samples += 1
                else:
                    stable_samples = 0
                if button_touch is None and stable_samples >= 2 and play:
                    x,y=play
                    shutil.copyfile(shot, dest/f"gallery-{row}-play.png")
                    shell("input","tap",str(x),str(y))
                    button_touch={"point":[x,y],"ms":elapsed,"preview_counter":marker[1]}
                    previous=None
                    continue
                if button_touch and previous is not None and 0 < (marker[1] - previous) % 256 <= 120:
                    shutil.copyfile(shot, path)
                    return {"ok": True, "viewer": last_activity, "component": player,
                            "candidates": candidates, "first_ms": first,
                            "advancing_ms": elapsed, "last_two": marks[-2:], "play_touch":button_touch, "external_dialogs":handled, "programme":letter, "reopened_from_launcher":reopened}
                previous = marker[1]
            else:
                previous = None
        if shot is not None and shot.exists():
            shutil.copyfile(shot, path)
    return {"ok": False, "viewer": last_activity, "candidates": candidates,
            "component": player, "play_touch":button_touch, "markers": marks[:15], "launch": launch[:300], "external_dialogs":handled, "programme":letter, "reopened_from_launcher":reopened}
