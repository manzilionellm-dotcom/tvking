"""Measure optical upper bounds on two alternating synthetic channels."""
import collections
import csv
import io
import json
import math
import sys
import time
from pathlib import Path

from PIL import Image
import subprocess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from optical_witness import APK_PACKAGE, adb, key, open_fixture, read_marker, screen
from preview_frames import full as normalized_full_marker, luma

KEYS = {"A": "KEYCODE_CHANNEL_UP", "B": "KEYCODE_CHANNEL_DOWN"}
PER_PHASE = 15
LIMIT = 35
SAMPLE_PERIOD = 0.35
ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)


def write(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False))
    tmp.replace(path)


def watch(target, start, deadline, writer, number, geometry):
    """A transition needs two increasing markers from the same capture route."""
    next_crosscheck = start + 9
    follow_secondary = False
    last_marker = {}
    classes = collections.Counter()
    while time.monotonic() < deadline:
        before = time.monotonic()
        hardware = follow_secondary or before >= next_crosscheck
        follow_secondary = False
        sensor = "android" if hardware else "primary"
        if hardware:
            next_crosscheck = before + 8
        try:
            if hardware:
                raw = adb("exec-out", "screencap", "-p", timeout=3)
                image = Image.open(io.BytesIO(raw)).convert("RGB")
            else:
                image = screen()
            geometry.add(tuple(image.size))
            ch, counter, _ = read_marker(image)
            if not ch and hardware:
                ch, counter = normalized_full_marker(luma(image))
            if not ch:
                pixels = list(image.convert("L").resize((16, 9)).getdata())
                kind = "near_black" if max(pixels) < 25 else "unclassified"
            else:
                kind = "target" if ch == target else "other_channel"
        except ERRORS:
            ch, counter, kind = None, None, "capture_error"
        end = time.monotonic()
        writer.writerow([number, before, end, ch, counter, sensor, kind])
        classes[kind] += 1
        previous = last_marker.get(sensor)
        if ch == target and previous is not None:
            last_time, last_counter = previous
            if end <= deadline and end - last_time <= 2 and 0 < (counter - last_counter) % 3000 < 300:
                return end, dict(classes)
        if ch and ch != target:
            last_marker.clear()
        last_marker[sensor] = (end, counter) if ch == target else None
        if hardware and ch == target:
            follow_secondary = True
        time.sleep(max(0, min(deadline, before + SAMPLE_PERIOD) - time.monotonic()))
    return None, dict(classes)


def initial(out, writer, geometry):
    attempts = []
    for attempt in range(2):
        setup = out / ('import-' + str(attempt + 1))
        setup.mkdir()
        try:
            if attempt:
                # Clear only the synthetic LAB data on the disposable, dedicated AVD.
                assert APK_PACKAGE == 'com.sevenmotion.tv.seven_tv.lab'
                assert adb('shell', 'getprop', 'ro.kernel.qemu').strip() == b'1'
                assert adb('shell', 'pm', 'clear', APK_PACKAGE).strip() == b'Success'
                adb('shell', 'am', 'start', '-n', APK_PACKAGE + '/com.example.tv_king.MainActivity')
                time.sleep(6)
            open_fixture(setup)
            start = time.monotonic()
            timestamp, counts = watch('A', start, start + 26, writer, 'onboard', geometry)
            if timestamp is None:
                key('KEYCODE_DPAD_CENTER')
                start = time.monotonic()
                timestamp, counts = watch('A', start, start + 30, writer, 'onboard-ok', geometry)
            attempts.append({'attempt': attempt + 1, 'confirmed_A': timestamp is not None, 'samples': counts})
            if timestamp is not None:
                write(out/'setup.json', attempts)
                return True
        except ERRORS as error:
            attempts.append({'attempt': attempt + 1, 'error_class': type(error).__name__})
        write(out/'setup.json', attempts)
    return False


def summarize(cases):
    summary = {}
    for phase in ('spaced', 'burst', 'all'):
        selected = cases if phase == 'all' else [r for r in cases if r['phase'] == phase]
        measured = [r['movement_upper_ms'] for r in selected if r['status'] == 'verified-motion']
        summary[phase] = dict(planned=len(selected), sent=sum(r['sent'] is True for r in selected),
                              unknown_dispatch=sum(r['sent'] is None for r in selected), verified=len(measured),
                              under_3000=sum(m < 3000 for m in measured), motion_seen_after_9000=sum(m > 9000 for m in measured),
                              statuses=dict(collections.Counter(r['status'] for r in selected)))
        if len(selected) == len(measured):
            summary[phase]['p95_upper_ms'] = sorted(measured)[math.ceil(.95 * len(measured)) - 1]
    return summary


def run(out):
    out.mkdir(parents=True, exist_ok=True)
    cases = [dict(number=i+1, phase='spaced' if i < PER_PHASE else 'burst',
                  target='BA'[i % 2], sent=False, status='not_attempted', movement_upper_ms=None)
             for i in range(PER_PHASE * 2)]
    geometry = set()

    def persist():
        write(out/'trials.json', cases)
        write(out/'summary.json', {'capture_sizes': sorted(geometry), 'deadline_seconds': LIMIT,
                                   'cadences': summarize(cases)})

    persist()
    with (out/'samples.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['trial','host_before_s','host_after_s','channel','counter','sensor','classification'])
        try:
            if not initial(out, writer, geometry):
                return False
            current = 'A'
            for case in cases:
                target = case['target']
                assert current != target
                # Same Android input and host clock as the qualified historical observer.
                start = time.monotonic()
                case.update(dispatch_s=start, sent=None, status='dispatch-uncertain')
                persist()
                key(KEYS[target])
                case.update(sent=True, status='command-returned')
                end, counts = watch(target, start, start + LIMIT, writer, str(case['number']), geometry)
                case['observations'] = counts
                if end is None:
                    case.update(status='target-unconfirmed-at-35s')
                    return False
                case.update(status='verified-motion', movement_upper_ms=round(1000 * (end - start), 3))
                current = target
                persist()
                if case['phase'] == 'spaced':
                    time.sleep(max(0, start + 5 - time.monotonic()))
        finally:
            persist()
            f.flush()
    return True


if __name__ == '__main__':
    sys.exit(0 if run(Path(sys.argv[1])) else 1)
