"""Generate continuously numbered, timestamped video and channel-specific audio."""
import argparse
import datetime as dt
import json
import os
import signal
import subprocess
import time
import zlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FPS = 25
WIDTH, HEIGHT = 640, 360
COLORS = ("#273c75", "#795520", "#38643f", "#743663", "#06495e", "#6a3140")
FONT = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 28)
SMALL = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 19)


def frame(channel, number, wall):
    pic = Image.new("RGB", (WIDTH, HEIGHT), COLORS[(channel - 1) % len(COLORS)])
    draw = ImageDraw.Draw(pic)
    draw.text((40, 35), f"CHANNEL {channel:02}   FRAME {number:08}", font=FONT)
    stamp = dt.datetime.fromtimestamp(wall, dt.timezone.utc).isoformat(timespec="milliseconds")
    draw.text((40, 95), stamp, font=SMALL)
    x = 35 + (number * 5 % 520)
    draw.rectangle((x, 165, x + 36, 201), fill="white")
    data = bytes([channel]) + (number % (1 << 24)).to_bytes(3, "big")
    payload = data + bytes([zlib.crc32(data) & 255])
    bits = "01" + "".join(f"{b:08b}" for b in payload)
    for i, bit in enumerate(bits):
        x = 26 + i * 14
        color = "white" if bit == "1" else "black"
        draw.rectangle((x, 248, x + 13, 291), fill=color)
        if os.environ.get("BENCH_TOP_WITNESS") == "1":
            draw.rectangle((x, 124, x + 13, 153), fill=color)
    return pic


def produce(root, channel, fixture=None):
    root.mkdir(exist_ok=True, parents=True)
    hz = 400 + (2 if fixture == "wrong-channel" else channel) * 100
    # Continuous pilot with a 10-fold amplitude accent on frames 0/25/50...
    expr = f"0.035*sin(2*PI*{hz}*t)*(1+9*lt(mod(t,1),0.08))"
    if fixture == "silent-freeze":
        expr += "*not(between(t,2,3.999999))"
    if fixture == "transition":
        expr = "if(lt(t,1),0.035*sin(2*PI*500*t),0.035*sin(2*PI*600*t))*(1+9*lt(mod(t,1),0.08))"
    args = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "rawvideo",
            "-pixel_format", "rgb24", "-video_size", "640x360", "-framerate", str(FPS),
            "-i", "pipe:0", "-f", "lavfi", "-i", f"aevalsrc={expr}:s=48000".replace(",", r"\,"),
            "-map", "0:v", "-map", "1:a", "-vf", "scale=1920:1080:flags=neighbor",
            "-c:v", "libx264", "-threads", "2", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-b:v", "4000k", "-minrate", "4000k", "-maxrate", "4000k", "-bufsize", "4000k",
            "-x264-params", "nal-hrd=cbr", "-g", "50", "-keyint_min", "50",
            "-sc_threshold", "0", "-c:a", "aac", "-b:a", "96k", "-shortest"]
    if fixture:
        args += ["-t", "6", str(root / (fixture + ".mp4"))]
    else:
        args += ["-f", "hls", "-hls_time", "2", "-hls_list_size", "9", "-hls_flags",
                 "delete_segments+independent_segments+temp_file", str(root / "live.m3u8")]
    stopping = False
    def request_stop(*args):
        nonlocal stopping
        stopping = True
    if not fixture:
        signal.signal(signal.SIGTERM, request_stop)
    start = time.monotonic()
    epoch = time.time()
    with subprocess.Popen(args, stdin=subprocess.PIPE) as encoder, (root / ((fixture or "live") + "-clock.csv")).open("w", buffering=1) as log:
        log.write("channel,frame,source_utc_s,source_monotonic_s\n")
        n = 0
        try:
            while not stopping and (not fixture or n < 150):
                if not fixture:
                    time.sleep(max(0, start + n / FPS - time.monotonic()))
                monotonic = time.monotonic()
                wall = epoch + n / FPS if fixture else time.time()
                ch = 2 if fixture == "wrong-channel" or (fixture == "transition" and n >= FPS) else channel
                visible = 49 if fixture in ("silent-freeze", "audio-only") and 50 <= n < 100 else n
                visible_wall = epoch + visible / FPS if fixture else wall
                encoder.stdin.write(frame(ch, visible, visible_wall).tobytes())
                log.write(f"{ch},{visible},{visible_wall:.6f},{monotonic:.6f}\n")
                n += 1
        finally:
            encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("video encoder failed")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    p.add_argument("channel", type=int, choices=range(1, 7))
    p.add_argument("--fixture", choices=("silent-freeze", "audio-only", "wrong-channel", "transition"))
    a = p.parse_args()
    produce(a.directory, a.channel, a.fixture)
