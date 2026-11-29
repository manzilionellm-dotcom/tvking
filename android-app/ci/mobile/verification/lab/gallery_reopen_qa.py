"""Observe a named, independently installed Gallery reading a public recording."""
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from PIL import Image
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


def public_view(row, dest):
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
    first = None
    marks = []
    last_activity = None
    path = dest / f"gallery-{row}.png"
    with tempfile.TemporaryDirectory() as directory:
        shot = None
        for _ in range(120):
            if time.monotonic() - since > 22:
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
                marker = witness(image)
                # Some Android viewers rotate their playback independently of the phone.
                if marker is None:
                    marker = witness(image.transpose(Image.Transpose.ROTATE_90))
                if marker is None:
                    marker = witness(image.transpose(Image.Transpose.ROTATE_270))
            last_activity = foreground()
            if marker and marker[0] == "A" and last_activity and last_activity.startswith(GALLERY + "/"):
                elapsed = round((time.monotonic() - since)*1000)
                if first is None:
                    first = elapsed
                marks.append([marker[1], elapsed])
                if previous is not None and 0 < (marker[1] - previous) % 256 <= 120:
                    shutil.copyfile(shot, path)
                    return {"ok": True, "viewer": last_activity, "component": player,
                            "candidates": candidates, "first_ms": first,
                            "advancing_ms": elapsed, "last_two": marks[-2:]}
                previous = marker[1]
            else:
                previous = None
        if shot is not None and shot.exists():
            shutil.copyfile(shot, path)
    return {"ok": False, "viewer": last_activity, "candidates": candidates,
            "component": player, "markers": marks[:15], "launch": launch[:300]}
