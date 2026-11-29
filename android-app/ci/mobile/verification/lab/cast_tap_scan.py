"""Observers du banc, sans ouvrir ni fermer de source ni activer un contrôle."""
import json
import re
import subprocess
import time
from pathlib import Path

from labui import PACKAGE, adb, label, tree
from phone_cast_return import foreground, play_icon
from media_fixture import witness
from input_space import geometry


def capture(out, mode, index, image, masks, start, renderer):
    # Capture des seuls écrans et libellés normalisés du catalogue de test.
    original=Path(out)/f"after-play-{mode}-{index:02d}.png"
    image.save(original)
    from optical_remote import fast_nodes
    nodes = [n for n in fast_nodes() if n.get("package") == PACKAGE]
    names = {
        "cellular":r"Cellular data|données mobiles",
        "continue":r"^Continue$|^Continuer$",
        "error":r"Try again|réessayer|unavailable|indisponible|impossible|erreur|failed",
        "cast_overlay":r"Playback continues on the TV|lecture continue sur|streaming to|Diffusion sur",
        "cast_button":r"Send to a TV|Envoyer.*télé",
        "reload":r"Reload stream|Recharger",
        "settings":r"Tracks|Pistes|Audio|Screen",
        "channel_A":r"Lab00001a",
        "channel_B":r"Lab00001b"
    }
    layout = {code:[n.get("bounds") for n in nodes if re.search(pattern,label(n),re.I)][:5]
              for code,pattern in names.items()}
    # Capture Android's compositor too; the host console can show a held or dimmed surface.
    try:
        import io
        from PIL import Image
        raw = subprocess.check_output(["adb","exec-out","screencap","-p"], timeout=4)
        with Image.open(io.BytesIO(raw)) as comp:
            comp.convert("RGB").save(Path(out)/f"after-play-android-{mode}-{index:02d}.png")
            android_optical = witness(comp)
    except (OSError, ValueError, subprocess.SubprocessError):
        android_optical = None
    cmds = adb("shell","dumpsys","media_session",timeout=8)
    slot = re.search(r"package="+re.escape(PACKAGE)+r"\b(.{0,1900})",cmds,re.S)
    state = re.search(r"state=PlaybackState\s*\{state=(\d+)",slot[1]) if slot else None
    with renderer.lock:
        events = [dict(e) for e in renderer.events if e["t"] >= start and e["event"] in
                  ("slot-open","slot-close","slot-refused","accepted-source","unsupported-fixture-uri")]
    glyph=play_icon(image,masks["play"])
    row=dict(elapsed_ms=round(1000*(time.monotonic()-start)), tap_window=index, native_state=state[1] if state else None, android_compositor_optical=android_optical,
             play_glyph=None if not glyph else [round(glyph[0],3),glyph[1],glyph[2]], visible=layout,
             app_foreground=foreground(), optical=witness(image), physical_capture=list(image.size), geometry=geometry(), events=events)
    with (Path(out)/"after-play-observations.jsonl").open("a") as dst:print(json.dumps(row),file=dst)


def capture_log(out, start):
    # N'exporter que des compteurs d'événements natifs sur le PID du LAB et leur horodatage.
    pid=adb("shell","pidof",PACKAGE).split()[0]
    proc=subprocess.run(["adb","logcat","-d","--pid",pid,"-T",start,"-v","epoch"],capture_output=True,text=True,timeout=15)
    patterns={"engine_open":r"ExoPlayerImpl: Init|setMediaItem|setUrl|prepareSource|setDataSource",
              "engine_stop":r"ExoPlayerImpl: Release|stopInternal|stopRenderer",
              "first_frame":r"renderedFirstFrame|onRenderedFirstFrame|first frame",
              "platform_error":r"PlaybackException|PlatformException|FATAL EXCEPTION|DataSourceException|BehindLiveWindowException",
              "connection_refused":r"Connection refused|ECONNREFUSED|UnknownHostException",
              "http_error":r"InvalidResponseCodeException|HTTP 4\d\d|HTTP 5\d\d",
              "motion":r"MotionEvent|dispatchPointer","native_media":r"MediaCodec|ExoPlayer|CCodec"}
    matched={}
    for name,pattern in patterns.items():
        times=[line.split()[0] for line in proc.stdout.splitlines() if re.search(pattern,line,re.I)]
        matched[name]=dict(count=len(times),first=times[:1],last=times[-1:])
    (Path(out)/"post-touch-native-events.json").write_text(json.dumps(dict(pid=int(pid),anchor=start,
        available=proc.returncode==0,signatures=matched),indent=2))
