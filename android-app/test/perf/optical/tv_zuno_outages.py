"""Measure the ZUNO TV preview and full-screen paths after a foreground M3U import."""
import io
import json
import time
from PIL import Image
from avd_smoke import adb, out, event
from interval_probe import sample
from outage_suite import run


def window(seconds, size=0):
    observations = []
    witnesses = []
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        obs, image = sample(adb, timeout=30)
        observations.append(obs)
        marker = obs.get("marker")
        if marker and marker["channel"] == 1 and marker["cell_px"] >= size:
            if witnesses and marker["frame"] <= witnesses[-1]["marker"]["frame"]:
                witnesses = []
            witnesses.append(obs)
            if len(witnesses) == 3:
                return observations, witnesses, image
        else:
            witnesses = []
    return observations, [], image


def main():
    directory = out / "tv-visible"
    directory.mkdir(exist_ok=True)
    data = {"fullscreen_attempts": []}
    target_file = directory / "observations.json"
    initial, moving, picture = window(30)
    data["initial_samples"] = initial
    (directory / "opening.png").write_bytes(picture)
    target_file.write_text(json.dumps(data, indent=2))
    if not moving:
        event("TV optical baseline unavailable")
        return
    width, height = Image.open(io.BytesIO(picture)).size
    threshold = .014 * width
    fix = moving[-1]["marker"]
    presentation = "fullscreen" if fix["cell_px"] >= threshold else "preview"
    # The 42-cell stripe identifies the video rectangle without Android view IDs.
    x = round(fix["stripe_first_white_x"] + 19 * fix["cell_px"])
    y = max(0, round(fix["stripe_y"] - 4 * fix["cell_px"]))
    for label, command in [("tap_visible_preview", ["input","tap",str(x),str(y)]),
                           ("remote_select", ["input","keyevent","KEYCODE_DPAD_CENTER"])]:
        if presentation == "fullscreen":
            break
        lo = time.monotonic_ns()
        adb("shell", *command)
        hi = time.monotonic_ns()
        samples, motion, picture = window(15, threshold)
        entry = dict(action=label, press_host_ns=[lo,hi], samples=samples, moving_fullscreen=motion)
        if motion:
            entry["fullscreen_observed_by_s"] = (motion[0]["end_ns"] - lo) / 1e9
            presentation = "fullscreen"
        data["fullscreen_attempts"].append(entry)
        (directory / (label+".png")).write_bytes(picture)
        target_file.write_text(json.dumps(data, indent=2))
    _, moving, picture = window(12)
    if not moving:
        event("TV optical baseline lost after navigation")
        return
    data["outage_display_mode"] = "fullscreen" if moving[-1]["marker"]["cell_px"] >= threshold else "preview"
    data["display_size"] = [width, height]
    data["fullscreen_minimum_cell_px"] = threshold
    data["immediately_before_suite"] = moving
    target_file.write_text(json.dumps(data, indent=2))
    run(adb, out)


if __name__ == "__main__":
    main()
