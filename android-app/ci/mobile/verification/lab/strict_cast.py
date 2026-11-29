"""Evidence for a live B -> Stop -> phone B return on the disposable LAB AVD."""
import re
import subprocess
import tempfile
import time
from collections import defaultdict
from xml.etree.ElementTree import ParseError


REMOTE = re.compile(r"Playback continues on the TV|lecture continue sur|connexion IPTV|streaming to|Diffusion sur", re.I)


def live_row(nodes, logical_size):
    """Require one current row of four equally sized, separated live controls."""
    from labui import PACKAGE, label

    app_nodes = [n for n in nodes if n.get("package") == PACKAGE]
    if not any(REMOTE.search(label(n)) for n in app_nodes):
        return []
    w, h = logical_size
    groups = defaultdict(dict)
    for node in app_nodes:
        if node.get("clickable") != "true" or node.get("enabled") != "true":
            continue
        coords = tuple(map(int, re.findall(r"-?\d+", node.get("bounds", ""))))
        if len(coords) != 4:
            continue
        l, t, r, b = coords
        width, height = r - l, b - t
        if (0 <= l < r <= w and .25*h < t < b < .93*h and .075*w < width < .24*w
                and .9 < width/max(1, height) < 1.1):
            groups[(t//4, b//4)][coords] = node
    good = []
    for group in groups.values():
        if len(group) != 4:
            continue
        row = sorted(group.items())
        widths = [box[2]-box[0] for box, node in row]
        gaps = [b[0][0]-a[0][2] for a, b in zip(row, row[1:])]
        if min(gaps) >= 0 and max(widths)-min(widths) <= 4 and max(gaps)-min(gaps) <= 6:
            good.append(row)
    return good[0] if len(good) == 1 else []


def decision(action, scores, bounds, previous):
    if len(bounds) != 4 or len(scores) != 4 or not all(scores):
        return None
    def match(i, glyph, threshold):
        m = scores[i]
        return m.get(glyph, 0) >= threshold and max(m, key=m.get) == glyph
    if action == "next":
        if match(3, "next", .66):
            return "Next glyph"
        if max(scores[3].values()) < .5:
            return "Next by four-control layout"
    if (action == "stop" and bounds == previous and match(2, "stop", .78)
            and match(3, "next", .63)):
        return "fresh Stop and Next glyphs"
    return None


def strict_control(apk, action, previous, log, limit=32):
    from optical_remote import current_control, fast_nodes
    from input_space import logical_image
    from phone_cast_return import foreground
    from poster_probe import screen
    from remote_controls import masks, score

    refs = masks(apk)
    deadline = time.monotonic() + limit
    last_bounds, diagnostic = [], "no live four-button row"
    while time.monotonic() < deadline:
        try:
            if foreground():
                nodes = fast_nodes()
                if action == "stop" or not nodes:
                    independent = current_control(action, previous, refs, log)
                    if independent:
                        return independent
                im = logical_image(screen())
                row = live_row(nodes, im.size)
                last_bounds = tuple(box for box, node in row)
                scores = [score(im, box, refs) for box in last_bounds]
                method = decision(action, scores, last_bounds, previous)
                if method and foreground():
                    idx = 3 if action == "next" else 2
                    log("remote-control", action=action, method=method, button_count=4, index=idx,
                        row=last_bounds, stop_iou=round(scores[2].get("stop", 0), 3),
                        next_iou=round(scores[3].get("next", 0), 3))
                    return row[idx][1], last_bounds
                diagnostic = "fresh row, geometry or glyphs unavailable"
        except (OSError, ValueError, RuntimeError, ParseError, subprocess.SubprocessError) as exc:
            diagnostic = type(exc).__name__
        time.sleep(.2)
    log("unavailable-remote-glyph", action=action, last_fresh_row=last_bounds, cause=diagnostic)
    raise TimeoutError("Fresh four-button Cast row unconfirmed for " + action)


def stop_receipt(events, active, start, expected_id):
    recent = [e for e in events if e["t"] >= start]
    return {
        "soap_stop": any(e["event"] == "soap" and e.get("action") == "Stop" for e in recent),
        "receiver_closed": any(e["event"] == "slot-close" and e.get("actor") == "receiver"
                               and e.get("letter") == "B" and e.get("id") == expected_id for e in recent),
        "receiver_B_slot": expected_id,
        "remaining_slots": len(active),
    }


def wait_stop(renderer, mode, start, expected_id, log, limit=22):
    deadline = start + limit
    while True:
        with renderer.lock:
            receipt = stop_receipt(renderer.events, renderer.active, start, expected_id)
        passed = receipt["soap_stop"] and receipt["receiver_closed"] and receipt["remaining_slots"] == 0
        if passed or time.monotonic() >= deadline:
            break
        time.sleep(.2)
    log("remote-stop", mode=mode, stop_touch=start, **receipt)
    if not passed:
        log("phone-return-not-measured", mode=mode, cause="receiver Stop incomplete", **receipt)
        raise RuntimeError("Stop did not release the active receiver B stream")


def phone_return(apk, renderer, out, mode, log):
    from input_space import project
    from labui import adb, label, tree, PACKAGE
    from media_fixture import witness
    from phone_cast_return import display, foreground, play_icon
    from remote_controls import masks

    from cast_tap_scan import capture, capture_log
    from optical_remote import fast_nodes, local_controls_visible
    templates = masks(apk)
    template = templates["play"]
    with tempfile.TemporaryDirectory() as folder:
        deadline = time.monotonic() + 18
        revealed = False
        while time.monotonic() < deadline:
            im = display(folder)
            if not foreground():
                time.sleep(.15)
                continue
            visible = [label(n) for n in fast_nodes() if n.get("package") == PACKAGE]
            if any(REMOTE.search(s) for s in visible) or (not visible and not local_controls_visible(im)):
                time.sleep(.15)
                continue
            hit = play_icon(im, template)
            if hit:
                iou, px, py = hit
                x, y = project((px, py), im.size)
                im.save(out / f"phone-play-{mode}.png")
                android_anchor = adb("shell", "date", "+%s.%3N").strip()
                start = time.monotonic()
                adb("shell", "input", "tap", str(x), str(y))
                log("local-play-touch", mode=mode, method="visible signed Material play_arrow_rounded",
                    iou=round(iou, 3), point=[x,y], focused=True, touch_clock=start)
                break
            if not revealed:
                w,h = im.size
                x,y = project((round(.36*w), round(.45*h)), im.size)
                adb("shell", "input", "tap", str(x), str(y))
                revealed = True
            time.sleep(.15)
        else:
            display(folder).save(out / f"phone-play-unavailable-{mode}.png")
            return {"ok": False, "cause": "visible local Play button unconfirmed", "visible_button_tapped": False}
        last, opens = None, []
        times = iter((0, 1, 4, 8, 16, 26))
        next_time = next(times, None)
        while time.monotonic() < start + 30:
            im = display(folder)
            frame = witness(im)
            if next_time is not None and time.monotonic() >= start + next_time:
                try:
                    capture(out, mode, next_time, im, templates, start, renderer)
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as err:
                    log("post-touch-observer-error", elapsed=next_time, error=type(err).__name__)
                next_time = next(times, None)
            with renderer.lock:
                opens = [e for e in renderer.events if e["event"] == "slot-open" and e.get("actor") == "phone"
                         and e.get("letter") == "B" and e["t"] >= start]
            if not opens or not frame or frame[0] != "B":
                last = None
                continue
            if last is not None and 0 < (frame[1]-last[1]) % 256 <= 126 and foreground():
                im.save(out / f"phone-return-{mode}.png")
                capture_log(out, android_anchor)
                return {"ok": True, "letter": "B", "requested_last": "B", "correct": True,
                        "frames": [last[1], frame[1]], "visible_button_tapped": True, "server_phone_open": ["B"],
                        "server_phone_open_id": opens[0]["id"], "elapsed_ms": round(1000*(time.monotonic()-start))}
            last = frame
        capture_log(out, android_anchor)
        return {"ok": False, "cause": "new phone B source and two advancing B frames unconfirmed",
                "visible_button_tapped": True, "server_phone_open": [e["letter"] for e in opens], "last_marker": last}


def proven_return(trace, source):
    """Rejouer les observations de la phase hors VPN sur les deux journaux bruts."""
    def stage(name):
        return [e for e in trace if e["stage"] == name and e.get("mode") == "off"]

    for remote in stage("remote-stop"):
        if not (remote["soap_stop"] and remote["receiver_closed"] and remote["remaining_slots"] == 0):
            continue
        slot = remote["receiver_B_slot"]
        touch = remote["stop_touch"]
        zap = next((e for e in trace if e["stage"] == "receiver-zap" and e.get("mode") == "off"
                    and e.get("channel") == "B" and e["t"] < touch), None)
        if zap is None:
            continue
        controls = [e for e in trace if e["stage"] == "remote-control" and e.get("button_count") == 4
                    and len(e.get("row", [])) == 4]
        paired = any(a.get("action") == "next" and a.get("index") == 3
                     and b.get("action") == "stop" and b.get("index") == 2
                     and b.get("stop_iou", 0) >= .78 and b.get("next_iou", 0) >= .63
                     and a["row"] == b["row"] and a["t"] <= zap["t"] <= b["t"] <= touch
                     for a in controls for b in controls)
        closed = any(e["event"] == "slot-close" and e.get("id") == slot and e.get("actor") == "receiver"
                     and e.get("letter") == "B" and touch <= e["t"] <= remote["t"] for e in source)
        stopped = any(e["event"] == "soap" and e.get("action") == "Stop"
                      and touch <= e["t"] <= remote["t"] for e in source)
        if not (paired and closed and stopped):
            continue
        for play in stage("local-play-touch"):
            start = play["touch_clock"]
            if (start < remote["t"] or not play.get("focused") or play.get("iou", 0) < .83
                    or play["method"] != "visible signed Material play_arrow_rounded"):
                continue
            for proof in stage("phone-after-stop"):
                frames = proof.get("frames", [])
                if not (proof.get("ok") and proof.get("visible_button_tapped") and proof.get("letter") == "B"
                        and len(frames) == 2 and 0 < (frames[1]-frames[0]) % 256 <= 126):
                    continue
                if any(e["event"] == "slot-open" and e.get("id") == proof["server_phone_open_id"]
                       and e.get("letter") == "B" and e.get("actor") == "phone" and start <= e["t"] <= proof["t"]
                       for e in source):
                    return True
    return False
