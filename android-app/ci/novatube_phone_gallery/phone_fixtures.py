"""Origines Android de test. Chaque source fournit une mire de mouvement et une tonalité AAC à 440 Hz."""
import contextlib
import functools
import http.server
from pathlib import Path
import subprocess
import tempfile
import threading
import time

PORT = 18471
ORIGIN = f"http://127.0.0.1:{PORT}"
KINDS = ("hls-ts", "separate-aac", "hls-fmp4", "direct-ts")


def source_options(realtime=True):
    common = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25",
              "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000"]
    if realtime:
        common.insert(4, "-re")
    return common


VIDEO = ["-c:v", "libx264", "-threads", "2", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
         "-b:v", "800k", "-g", "50", "-keyint_min", "50", "-sc_threshold", "0"]
AUDIO = ["-c:a", "aac", "-ac", "2", "-b:a", "128k"]
HLS = ["-f", "hls", "-hls_time", "2", "-hls_list_size", "8", "-hls_delete_threshold", "4",
       "-hls_flags", "delete_segments+temp_file+independent_segments"]


def start_hls(root, kind):
    args = source_options()
    if kind == "separate-aac":
        # Même horloge de départ ; la variante vidéo ne contient aucun octet audio.
        (root / "sound").mkdir()
        (root / "live.m3u8").write_text(
            '#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-INDEPENDENT-SEGMENTS\n'
            '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="sound",NAME="Test",LANGUAGE="en",DEFAULT=YES,AUTOSELECT=YES,URI="sound/audio.m3u8"\n'
            '#EXT-X-STREAM-INF:BANDWIDTH=1100000,RESOLUTION=640x360,CODECS="avc1.42c01e,mp4a.40.2",AUDIO="sound"\nvideo.m3u8\n')
        args += ["-map", "0:v:0"] + VIDEO + HLS + ["-hls_segment_filename", str(root / "video-%08d.ts"), str(root / "video.m3u8")]
        args += ["-map", "1:a:0"] + AUDIO + HLS + ["-hls_segment_filename", str(root / "sound/audio-%08d.ts"), str(root / "sound/audio.m3u8")]
        masks = ("video-*.ts", "sound/audio-*.ts")
    else:
        ext = "m4s" if kind == "hls-fmp4" else "ts"
        args += ["-map", "0:v:0", "-map", "1:a:0"] + VIDEO + AUDIO + HLS
        if kind == "hls-fmp4":
            args += ["-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", "init.mp4"]
        args += ["-hls_segment_filename", str(root / ("live-%08d." + ext)), str(root / "live.m3u8")]
        masks = ("live-*." + ext,)
    process = subprocess.Popen(args)
    return process, masks


def stop_encoder(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


@contextlib.contextmanager
def local_channel(kind):
    if kind not in KINDS:
        raise ValueError(f"Flux de test inconnu : {kind}")
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        path = "/channel.ts" if kind == "direct-ts" else "/live.m3u8"
        (root / "channels.m3u").write_text(
            '#EXTM3U\n#EXTINF:-1 tvg-id="qa.phone" group-title="Test",Mire locale\n' + ORIGIN + path + "\n")
        stats = {"requests": {}, "scenario": kind, "playlist": path}
        lock = threading.Lock()
        stopping = threading.Event()

        class LocalHandler(http.server.SimpleHTTPRequestHandler):
            def do_GET(self):
                with lock:
                    name = self.path.split("?", 1)[0]
                    stats["requests"][name] = stats["requests"].get(name, 0) + 1
                if kind != "direct-ts" or name != "/channel.ts":
                    return super().do_GET()
                # Un vrai direct HTTP continue jusqu'à la déconnexion du client, sans taille ni Range.
                # Chaque lecteur démarre un remultiplexage léger avec PCR/PTS continus.
                self.send_response(200)
                self.send_header("Content-Type", "video/mp2t")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                cmd = ["ffmpeg", "-nostdin", "-v", "error", "-re", "-stream_loop", "-1", "-i", str(root / "reference.mp4"),
                       "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", "-mpegts_flags", "+resend_headers", "-f", "mpegts", "pipe:1"]
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                try:
                    while not stopping.is_set():
                        block = proc.stdout.read(188 * 160)
                        if not block:
                            break
                        self.wfile.write(block)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    proc.stdout.close()
                    stop_encoder(proc)

            def log_message(self, fmt, *values):
                pass

        generator = None
        server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(LocalHandler, directory=work))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        try:
            if kind == "direct-ts":
                subprocess.run(source_options(False) + ["-t", "20", "-map", "0:v:0", "-map", "1:a:0"] + VIDEO + AUDIO
                               + [str(root / "reference.mp4")], check=True, timeout=30)
            else:
                generator, masks = start_hls(root, kind)
                deadline = time.monotonic() + 40
                while any(len(list(root.glob(mask))) < 3 for mask in masks):
                    if generator.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("Échec du générateur de chaîne " + kind)
                    time.sleep(.2)
                stats["master"] = (root / "live.m3u8").read_text()
            thread.start()
            yield stats
        finally:
            stopping.set()
            if thread.is_alive():
                server.shutdown()
                thread.join()
            server.server_close()
            if generator is not None:
                stop_encoder(generator)
