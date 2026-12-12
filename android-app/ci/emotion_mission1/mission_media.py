#!/usr/bin/env python3
"""Mires A/B uniquement locales ; aucun fournisseur, secret ou APK tiers.

Les champs saisis par l'AVD restent dans le répertoire de travail privé.
Le journal public expose des compteurs et des noms de scénarios, jamais des
requêtes HTTP. Les deux APK reçoivent exactement les mêmes octets M3U/média.
"""

import argparse
import json
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from witness_server import generate, write_json


class State:
    def __init__(self, directory):
        self.directory = directory
        self.lock = threading.Lock()
        self.stats = {"synthetic_only": True, "playlist_requests": 0,
                      "playlist_responses_complete": 0, "stream_requests": 0,
                      "playlist_failures": 0, "playlist_bytes_sent": 0,
                      "invalid_requests": 0, "rejected_overlap": 0,
                      "active_ts": 0, "max_active_ts": 0}
        self.save()

    def save(self):
        write_json(self.directory / "stats.json", self.stats)

    def event(self, **increments):
        with self.lock:
            for key, value in increments.items():
                self.stats[key] = self.stats.get(key, 0) + value
            self.save()

    def control(self):
        try:
            return json.loads((self.directory / "control.json").read_text())
        except (OSError, ValueError):
            return {}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        return

    def body(self, data, kind, status=200, delay=0, on_chunk=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            for offset in range(0, len(data), 8192):
                self.wfile.write(data[offset:offset+8192])
                self.wfile.flush()
                if on_chunk:
                    on_chunk(len(data[offset:offset+8192]))
                if delay:
                    time.sleep(delay)
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        name = urlsplit(self.path).path
        state = self.server.state
        settings = state.control()
        if name.startswith("/playlist-") and name.endswith(".m3u"):
            source = state.directory / name.removeprefix("/")
            if settings.get("playlist_offline") or not source.is_file():
                state.event(playlist_failures=1)
                self.body(b"", "text/plain", 503)
                return
            state.event(playlist_requests=1)
            self.body(source.read_bytes(), "audio/x-mpegurl", delay=float(settings.get("playlist_chunk_delay", 0)),
                      on_chunk=lambda count: state.event(playlist_bytes_sent=count))
            state.event(playlist_responses_complete=1)
            return
        if settings.get("stream_offline"):
            self.body(b"", "text/plain", 503)
            return
        if name == "/idle.ts":
            self.body(b"", "text/plain", 404)
            return
        if name == "/invalid.ts":
            state.event(invalid_requests=1)
            if not settings.get("recover_invalid"):
                self.body(b"", "text/plain", 404)
                return
            name = "/B.ts"
        if name.startswith("/hls/"):
            source = state.directory / name.removeprefix("/")
            if ".." in name or not source.is_file():
                self.body(b"", "text/plain", 404)
                return
            if name.endswith(".m3u8"):
                state.event(stream_requests=1)
                time.sleep(float(settings.get("connection_delay", 0)))
            self.body(source.read_bytes(), "application/vnd.apple.mpegurl" if name.endswith(".m3u8") else "video/mp2t")
            return
        if name not in ("/A.ts", "/B.ts"):
            self.body(b"", "text/plain", 404)
            return
        channel = name[1]
        state.event(stream_requests=1)
        if self.command == "HEAD":
            self.body(b"", "video/mp2t")
            return
        # Le nombre de sockets reste une observation. On ne refuse pas le
        # nouveau lecteur sur une fermeture TCP encore non observée côté serveur.
        state.event(active_ts=1)
        with state.lock:
            state.stats["max_active_ts"] = max(state.stats["max_active_ts"], state.stats["active_ts"])
            state.save()
        process = None
        try:
            time.sleep(float(settings.get("connection_delay", 0)))
            self.send_response(200)
            self.send_header("Content-Type", "video/mp2t")
            self.send_header("Connection", "close")
            self.end_headers()
            process = subprocess.Popen(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                "-re", "-stream_loop", "-1", "-i", str(state.directory / (channel+".mp4")),
                "-c", "copy", "-f", "mpegts", "pipe:1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            while not state.control().get("stream_offline"):
                packet = process.stdout.read(1316)
                if not packet:
                    break
                self.wfile.write(packet)
                self.wfile.flush()
        except (OSError, BrokenPipeError, ConnectionResetError):
            pass
        finally:
            self.close_connection = True
            if process:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            state.event(active_ts=-1)


def fixtures(directory, port):
    generate(directory)
    for channel in ("A", "B"):
        destination = directory / "hls" / channel
        destination.mkdir(parents=True, exist_ok=True)
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-stream_loop", "9",
               "-i", str(directory/(channel+".mp4")), "-t", "120", "-c", "copy", "-hls_time", "1",
               "-hls_playlist_type", "vod", "-hls_segment_filename", str(destination/"segment-%03d.ts"),
               str(destination/"index.m3u8")]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for protocol in ("ts", "hls"):
        for count in (5, 3000, 25000):
            base = f"http://127.0.0.1:{port}"
            stream = lambda channel: base+f"/{channel}.ts" if protocol == "ts" else base+f"/hls/{channel}/index.m3u8"
            entries = [("QA Idle", "Emotion Witness", base+"/idle.ts"),
                       ("QA Witness B", "Emotion Witness", stream("B")),
                       ("QA Witness A", "Emotion Witness", stream("A")),
                       ("QA Unavailable", "QA Recovery", base+"/invalid.ts"),
                       ("QA Recovery", "QA Recovery", stream("B"))]
            entries += [(f"QA Extra {i:05d}", f"QA Group {1+(i-5)//100:03d}", stream("A")+f"?entry={i}")
                        for i in range(5, count)]
            lines = ["#EXTM3U"]
            for i, (name, group, url) in enumerate(entries):
                lines.extend([f'#EXTINF:-1 tvg-id="mission.qa.{i}" group-title="{group}",{name}', url])
            (directory/f"playlist-{count}-{protocol}.m3u").write_text("\n".join(lines)+"\n")
    # Groupe distinct, visible près du haut : on vérifie les 25 000 nouvelles
    # entrées sans présumer si l'app agrège ou remplace la source active.
    lines = ["#EXTM3U"]
    for i in range(1, 25001):
        lines.extend([f'#EXTINF:-1 tvg-id="mission.recovery.{i}" group-title="AA Recovery Import",QA Recovery {i:05d}',
                      f"http://127.0.0.1:{port}/A.ts?recovery={i}"])
    (directory/"playlist-recovery-25000-ts.m3u").write_text("\n".join(lines)+"\n")
    write_json(directory/"control.json", {})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18472)
    args = parser.parse_args()
    fixtures(args.directory, args.port)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    server.state = State(args.directory)
    (args.directory/"ready").write_text("ready\n")
    server.serve_forever()


if __name__ == "__main__":
    main()
