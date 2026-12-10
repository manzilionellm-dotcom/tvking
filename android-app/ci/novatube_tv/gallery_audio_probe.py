"""Tester le vrai bouton REC et mesurer le signal du film public indépendamment du lecteur."""
import argparse
import io
import re
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def materialize(channel, dest, kind, marker):
    # Un encodeur et une même horloge en cas de pistes vidéo/audio HLS séparées.
    video_filter = "drawbox=x=400:y=615:w=1120:h=105:color=black:t=fill," + marker(channel)
    rate = 440 if channel == "A" else 660
    inp = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-re", "-f", "lavfi", "-i",
           "testsrc2=size=1920x1080:rate=25", "-f", "lavfi", "-i", f"sine=frequency={rate}:sample_rate=48000"]
    video = ["-vf", video_filter, "-c:v", "libx264", "-threads", "2", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             "-g", "50", "-keyint_min", "50", "-sc_threshold", "0", "-b:v", "3M"]
    enc = kind if kind in ("ac3", "eac3", "mp2") else "aac"
    audio = ["-c:a", enc, "-ac", "2", "-b:a", "128k"]
    hls = ["-f", "hls", "-hls_time", "2", "-hls_list_size", "8", "-hls_delete_threshold", "2",
           "-hls_flags", "delete_segments+temp_file+independent_segments", "-hls_segment_filename"]
    if kind == "video-high-av-low":
        # Deux variantes valides : la meilleure image est volontairement muette.
        (dest / "av").mkdir()
        (dest / "index.m3u8").write_text(
            '#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-INDEPENDENT-SEGMENTS\n'
            '#EXT-X-STREAM-INF:BANDWIDTH=4000000,RESOLUTION=1920x1080,CODECS="avc1.42c028"\nvideo.m3u8\n'
            '#EXT-X-STREAM-INF:BANDWIDTH=1700000,RESOLUTION=960x540,CODECS="avc1.42c028,mp4a.40.2"\nav/track.m3u8\n',
            encoding="utf-8")
        smaller_video = [value if value != video_filter else video_filter + ",scale=960:540" for value in video]
        smaller_video[smaller_video.index("3M")] = "1300k"
        args = (inp + ["-map", "0:v:0"] + video + hls + [str(dest / "segment%08d.ts"), str(dest / "video.m3u8")]
                + ["-map", "0:v:0", "-map", "1:a:0"] + smaller_video + audio + hls
                + [str(dest / "av" / "seg%08d.ts"), str(dest / "av/track.m3u8")])
    elif kind == "separate-aac":
        (dest / "audio").mkdir()
        (dest / "index.m3u8").write_text(
            '#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-INDEPENDENT-SEGMENTS\n'
            '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="sound",NAME="Français",LANGUAGE="fr",DEFAULT=YES,AUTOSELECT=YES,URI="audio/track.m3u8"\n'
            '#EXT-X-STREAM-INF:BANDWIDTH=4000000,CODECS="avc1.42c028,mp4a.40.2",AUDIO="sound"\nvideo.m3u8\n', encoding="utf-8")
        args = (inp + ["-map", "0:v:0"] + video + hls + [str(dest / "segment%08d.ts"), str(dest / "video.m3u8")]
                + ["-map", "1:a:0"] + audio + hls + [str(dest / "audio" / "aud%08d.ts"), str(dest / "audio/track.m3u8")])
    else:
        args = (inp + ["-map", "0:v:0", "-map", "1:a:0"] + video + audio
                + hls + [str(dest / "segment%08d.ts"), str(dest / "index.m3u8")])
    return subprocess.Popen(args)


def aac_packet_headers(movie):
    listing = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a:0",
        "-read_intervals", "%+#12", "-show_packets", "-show_entries", "packet=pos,size", "-of", "json", str(movie)]))
    rows = []
    with Path(movie).open("rb") as stream:
        for packet in listing.get("packets", []):
            stream.seek(int(packet["pos"]))
            sample = stream.read(int(packet["size"]))
            offset = frames = 0
            while offset + 7 <= len(sample):
                a = sample[offset:offset+7]
                if a[0] != 255 or a[1] & 0xF6 != 0xF0:
                    break
                size = (a[3] & 3) << 11 | a[4] << 3 | (a[5] >> 5)
                if size < (7 if a[1] & 1 else 9) or offset + size > len(sample):
                    break
                frames += 1
                offset += size
            rows.append(frames if offset == len(sample) else 0)
    return {"examined": len(rows), "with_complete_adts": sum(n > 0 for n in rows),
            "adts_frames_per_sample": rows}


def measure_file(movie, where, channel, audio_tone):
    probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                       "format=format_name,duration:stream=codec_type,codec_name,duration", "-of", "json", str(movie)]))
    out = {"probe": probe, "status": "incomplete"}
    if any(s.get("codec_name") == "aac" for s in probe.get("streams", [])):
        out["aac_packets"] = aac_packet_headers(movie)
    try:
        # Deux empreintes de trame décodées distinctes excluent vidéo absente ou fixe.
        frames = subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin", "-i", str(movie), "-map", "0:v:0",
                                        "-t", "4", "-vf", "fps=2,scale=160:90", "-f", "framemd5", "-"], text=True)
        hashes = [l.rsplit(",", 1)[-1].strip() for l in frames.splitlines() if l and not l.startswith("#")]
        out["distinct_video_frames"] = len(set(hashes))
        if len(set(hashes)) < 3:
            raise RuntimeError("Moins de trois images distinctes")
        out["audio"] = audio_tone(movie, where / "tone.pcm", channel)
        out["status"] = "passed"
    except (RuntimeError, subprocess.SubprocessError) as err:
        out["error"] = str(err)
    return out


def normalize_message(text):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def watch_recording_result(ui, output, timeout):
    from PIL import Image
    # NOVATUBE place le résultat REC dans la moitié inférieure de l’image, pendant trois secondes.
    phrases = ("the recording didn t start", "the recording did not start", "the recording didnt start",
               "this recording has no picture yet", "the recording could not be closed")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        png = ui.adb("exec-out", "screencap", "-p", binary=True, timeout=6)
        with Image.open(io.BytesIO(png)) as image:
            clipped = image.convert("RGB").crop((0, image.height // 3, image.width, image.height * 9 // 10))
            frame = io.BytesIO()
            clipped.save(frame, format="PNG")
        ocr = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "11"],
                             input=frame.getvalue(), capture_output=True, timeout=8)
        text = normalize_message(ocr.stdout.decode(errors="replace"))
        found = next((p for p in phrases if p in text), None)
        if found:
            (output / "refus-rec.png").write_bytes(png)
            return found
        time.sleep(.15)
    return None


def android_audio(device, row, channel):
    pkg = "test.qa.galleryaudio"
    device.shell("run-as", pkg, "rm", "-f", "files/result.json")
    device.shell("am", "start", "-W", "-f", "1", "-a", "android.intent.action.VIEW",
                 "-d", "content://media/external/video/media/" + row["id"], "-t", row["mime_type"],
                 "--ei", "frequency", str(440 if channel == "A" else 660), "-n", pkg + "/.Probe")
    for unused in range(35):
        try:
            return json.loads(device.shell("run-as", pkg, "cat", "files/result.json"))
        except (json.JSONDecodeError, subprocess.SubprocessError):
            time.sleep(1)
    return {"status": "incomplete", "error": "Aucun résultat du décodeur Android"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bench-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--secondary", choices=("aac", "ac3", "eac3", "mp2", "separate-aac", "video-high-av-low"), required=True)
    parser.add_argument("--seconds", type=int, default=20)
    parser.add_argument("--package", default="com.sevenmotion.novatube.tv.qa")
    parser.add_argument("--apk-sha", required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.bench_dir.resolve()))
    import channel_failure_benchmark as playback
    from regional_live_source import marker
    from verify_local_recording import Device, wait_for_new_movie, audio_tone
    serial = os.environ.get("ANDROID_SERIAL", "emulator-5580")
    device = Device(serial)
    ui = playback.PlaybackUI(args.output, serial, package=args.package)
    report = {"apk_sha256": args.apk_sha, "android_api": device.shell("getprop", "ro.build.version.sdk"),
              "package": args.package, "scenario": args.secondary, "recordings": {}, "status": "incomplete"}
    for port in (8788, playback.PORT):
        ui.adb("reverse", f"tcp:{port}", f"tcp:{port}")
    base = device.shell("pm", "path", args.package).splitlines()[0].removeprefix("package:")
    if device.shell("sha256sum", base).split()[0] != args.apk_sha:
        raise RuntimeError("Empreinte de l’APK installé incorrecte")
    playback.encode = lambda channel, dest: materialize(channel, dest, "aac" if channel == "A" else args.secondary, marker)
    try:
        with playback.fixture() as (evidence, lock):
            opening = playback.launch(ui, 0, evidence, lock, report)
            if opening.get("motion_upper_s") is None:
                raise RuntimeError("La première mire n’a pas joué au premier plan")
            for channel, kind in (("A", "aac"), ("B", args.secondary)):
                case = report["recordings"][channel] = {"fixture": kind, "status": "incomplete"}
                try:
                    if channel == "B":
                        ui.adb("shell", "input", "keyevent", "KEYCODE_CHANNEL_DOWN")
                    motion = playback.observe(ui, time.monotonic(), 25, channel)
                    if motion["motion_upper_s"] is None:
                        raise RuntimeError("Le marqueur animé de la bonne chaîne n’est pas à l’écran")
                    rows = set(device.rows())
                    device.key("KEYCODE_R")
                    if kind == "separate-aac" and os.environ.get("GALLERY_PUBLIC_APK"):
                        refusal = watch_recording_result(ui, args.output, args.seconds)
                        if not refusal:
                            device.key("KEYCODE_R")
                            refusal = watch_recording_result(ui, args.output, 8)
                        case["explicit_ui_refusal"] = refusal
                        if refusal:
                            # Une copie asynchrone ou partielle ne valide pas le refus. Si une ligne
                            # apparaît, elle suit obligatoirement les contrôles du film et du PCM.
                            deadline = time.monotonic() + 40
                            while time.monotonic() < deadline:
                                new_rows = [r for key, r in device.rows().items()
                                            if key not in rows and r["owner"] == args.package]
                                if new_rows:
                                    break
                                time.sleep(1)
                            else:
                                case.update(status="explicit-refusal", new_public_rows=0,
                                            observation_after_refusal_s=40, motion_before_rec=True)
                                continue
                    else:
                        time.sleep(args.seconds)
                        device.key("KEYCODE_R")
                    movie_row = wait_for_new_movie(device, rows, args.package, "Movies/NOVATUBE", 75)
                    case["media_store"] = movie_row
                    movie = args.output / ("galerie-" + channel + Path(movie_row["name"]).suffix)
                    case["public_sha256"] = device.export(movie_row, movie)
                    case["external_decode"] = measure_file(movie, args.output, channel, audio_tone)
                    case["status"] = case["external_decode"]["status"]
                except Exception as err:
                    case["error"] = str(err)
                (args.output / "gallery-audio.json").write_text(json.dumps(report, indent=2))
        # La lecture indépendante quitte le direct : l'effectuer après les deux enregistrements.
        for channel, case in report["recordings"].items():
            if "media_store" in case:
                case["android_external_decoder"] = android_audio(device, case["media_store"], channel)
                if case["android_external_decoder"].get("status") != "passed":
                    case["status"] = "incomplete"
        report["status"] = "passed" if all(c["status"] in ("passed", "explicit-refusal") for c in report["recordings"].values()) else "incomplete"
    finally:
        (args.output / "gallery-audio.json").write_text(json.dumps(report, indent=2) + "\n")
    if report["status"] != "passed":
        raise RuntimeError("Lire gallery-audio.json pour chaque fichier et chaque décodeur")

if __name__ == "__main__":
    main()
