#!/usr/bin/env python3
"""Mires locales fabriquées pour Emotion ; aucun flux externe n'est consulté.

Le petit serveur Xtream annonce une seule connexion. Chaque ouverture média
est comptée et une seconde connexion est refusée : les bascules sont donc
testables sans utiliser le compte privé du propriétaire. Ne pas importer une
playlist fournisseur dans ce serveur et ne pas l'exposer sur le réseau.
"""

import argparse
import errno
import json
import os
import select
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PALETTES = {
    "A": [(230, 30, 30), (30, 220, 30), (30, 30, 230), (230, 220, 30)],
    "B": [(30, 220, 220), (220, 30, 220), (230, 220, 30), (30, 30, 230)],
}


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def generate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    # Les quatre blocs colorés identifient la chaîne ; le centre est animé.
    # Une vieille image de B ne peut donc pas valider le démarrage de A.
    locations = [(32, 18), (512, 18), (32, 288), (512, 288)]
    for channel, palette in PALETTES.items():
        target = directory / (channel + ".mp4")
        filters = ["testsrc2=size=640x360:rate=25"]
        for (x, y), rgb in zip(locations, palette):
            color = "0x" + "".join(f"{v:02x}" for v in rgb)
            filters.append(f"drawbox=x={x}:y={y}:w=96:h=54:color={color}:t=fill")
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
               "-f", "lavfi", "-i", ",".join(filters), "-f", "lavfi", "-i",
               f"sine=frequency={330 if channel == 'A' else 440}:sample_rate=48000", "-t", "12", "-c:v",
               "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
               "-g", "25", "-c:a", "aac", "-b:a", "64k", "-movflags",
               "+faststart", str(target)]
        completed = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if completed.returncode:
            raise RuntimeError("synthetic_media_generation_failed")
    write_json(directory / "fixture-metadata.json", {
        "origin": "Generated locally with FFmpeg testsrc2 and sine; no external media",
        "size": [640, 360], "fps": 25, "video": "H264", "audio": "AAC 48kHz",
        "audioFrequencyHz": {"A": 330, "B": 440},
        "durationPerLoopSeconds": 12, "palettes": PALETTES,
        "accountMaxConnections": 1,
    })


class State:
    def __init__(self, directory, stats, control, extra_channels=0, idle_first=False):
        self.directory, self.stats, self.control = directory, stats, control
        self.lock = threading.Lock()
        self.active = 0
        self.connections = {}
        self.extra_channels = extra_channels
        # Stable IDs/URLs, optionally display Idle first so an app relaunch
        # cannot briefly start A before it restores the saved selection.
        # Both immutable APKs receive exactly the same order in CI.
        self.entries = ([(3, "QA Idle"), (2, "QA Witness B"), (1, "QA Witness A")]
                        if idle_first else [(1, "QA Witness A"), (2, "QA Witness B"), (3, "QA Idle")])
        self.started = time.monotonic()
        self.data = {"active": 0, "maxActive": 0, "opens": 0,
                     "rejectedOverlap": 0, "events": [], "syntheticOnly": True,
                     "catalogueChannels": 3+extra_channels,
                     "baseChannelOrder": [name for _, name in self.entries]}
        self.save()

    def offline(self):
        try:
            return bool(json.loads(self.control.read_text()).get("offline", False))
        except (OSError, ValueError):
            return False

    def save(self):
        write_json(self.stats, self.data)

    def event(self, kind, channel=None):
        self.data["events"].append({"seconds": round(time.monotonic()-self.started, 3),
                                    "event": kind, "channel": channel})
        self.data["active"] = self.active
        self.save()

    def acquire(self, channel, peer=None):
        with self.lock:
            # A stopped decoder may have sent FIN/RST while its old writer
            # thread has not yet attempted its next packet. Observe that
            # close before admitting the next request, rather than calling
            # a delayed server bookkeeping update an app overlap.
            for identity, (old_channel, old_peer) in list(self.connections.items()):
                try:
                    readable, _, _ = select.select([old_peer], [], [], 0)
                    closed = bool(readable) and old_peer.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) == b""
                except BlockingIOError:
                    closed = False
                except ConnectionResetError:
                    closed = True
                except OSError as error:
                    closed = error.errno in (errno.EBADF, errno.ENOTCONN, errno.ECONNRESET)
                except ValueError:
                    closed = old_peer.fileno() < 0
                if closed:
                    self.connections.pop(identity)
                    self.active -= 1
                    self.event("client_close_observed_before_next_open", old_channel)
            if self.active:
                self.data["rejectedOverlap"] += 1
                self.event("overlap_refused", channel)
                return False
            self.active += 1
            if peer is not None:
                self.connections[id(peer)] = (channel, peer)
            self.data["opens"] += 1
            self.data["maxActive"] = max(self.active, self.data["maxActive"])
            self.event("open", channel)
            return True

    def release(self, channel, peer=None):
        with self.lock:
            if peer is not None and self.connections.pop(id(peer), None) is None:
                return  # already released after an observed FIN/RST
            self.active -= 1
            self.event("close", channel)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        # Aucune URL, aucun formulaire, aucune ligne de requête dans les logs.
        return

    def small(self, body, content_type="application/json", status=200):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query)
        state = self.server.state
        if state.offline():
            self.small(b"", "text/plain", 503)
            return
        if parsed.path.endswith("/player_api.php"):
            action = query.get("action", [""])[0]
            if action == "get_live_categories":
                body = [{"category_id": "1", "category_name": "Emotion Witness", "parent_id": 0}]
                body += [{"category_id": str(2+i), "category_name": f"QA Group {i+1:03d}", "parent_id": 0}
                         for i in range((state.extra_channels+49)//50)]
            elif action == "get_live_streams":
                body = [{"num": position, "name": name, "stream_type": "live", "stream_id": i,
                         "stream_icon": "", "epg_channel_id": "", "category_id": "1",
                         "container_extension": "ts", "tv_archive": 0}
                        for position, (i, name) in enumerate(state.entries, 1)]
                body += [{"num": 4+i, "name": f"QA Extra {i+1:05d}", "stream_type": "live", "stream_id": 4+i,
                          "stream_icon": "", "epg_channel_id": "", "category_id": str(2+i//50),
                          "container_extension": "ts", "tv_archive": 0}
                         for i in range(state.extra_channels)]
                if query.get("category_id"):
                    body = [row for row in body if row["category_id"] == query["category_id"][0]]
            elif action:
                body = []
            else:
                body = {"user_info": {"username": "qa", "password": "qa", "auth": 1,
                         "status": "Active", "exp_date": None, "is_trial": "0",
                         "active_cons": str(state.active), "max_connections": "1",
                         "allowed_output_formats": ["ts"]},
                        "server_info": {"url": "127.0.0.1", "port": str(self.server.server_port),
                         "server_protocol": "http", "timezone": "UTC"}}
            self.small(body)
            return
        if parsed.path.endswith("/get.php") or parsed.path.endswith(".m3u"):
            origin = f"http://127.0.0.1:{self.server.server_port}"
            lines = ["#EXTM3U"]
            for i, name in state.entries:
                lines.extend([f'#EXTINF:-1 tvg-id="qa.{i}" group-title="Emotion Witness",{name}',
                              f"{origin}/live/qa/qa/{i}.ts"])
            for i in range(state.extra_channels):
                lines.extend([f'#EXTINF:-1 tvg-id="qa.{4+i}" group-title="QA Group {1+i//50:03d}",QA Extra {i+1:05d}',
                              f"{origin}/live/qa/qa/{4+i}.ts"])
            self.small(("\n".join(lines) + "\n").encode(), "audio/x-mpegurl")
            return
        leaf = parsed.path.rsplit("/", 1)[-1]
        channel = {"1.ts": "A", "2.ts": "B", "A.ts": "A", "B.ts": "B"}.get(leaf)
        if channel is None and leaf.endswith(".ts") and leaf[:-3].isdigit():
            identifier = int(leaf[:-3])
            if 4 <= identifier < 4+state.extra_channels:
                channel = "A" if identifier % 2 == 0 else "B"
        if channel is None:
            self.small(b"", "text/plain", 404)
            return
        if self.command == "HEAD":
            self.small(b"", "video/mp2t")
            return
        if not state.acquire(channel, self.connection):
            self.small(b"", "text/plain", 458)
            return
        process = None
        try:
            self.send_response(200)
            self.send_header("Content-Type", "video/mp2t")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            process = subprocess.Popen(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel",
                "error", "-re", "-stream_loop", "-1", "-i", str(state.directory / (channel + ".mp4")),
                "-c", "copy", "-f", "mpegts", "pipe:1"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            while not state.offline():
                packet = process.stdout.read(1316)
                if not packet:
                    break
                self.wfile.write(packet)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            pass
        finally:
            self.close_connection = True
            if process is not None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            state.release(channel, self.connection)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18472)
    parser.add_argument("--generate-only", action="store_true")
    parser.add_argument("--extra-channels", type=int, default=0)
    parser.add_argument("--idle-first", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    generate(args.directory)
    if args.generate_only:
        return
    control, stats = args.directory / "control.json", args.directory / "server-stats.json"
    write_json(control, {"offline": False})
    # Ce fichier reste une entrée locale ; le benchmark ne le copie jamais.
    (args.directory / "playlist-url.txt").write_text(
        f"http://127.0.0.1:{args.port}/get.php?username=qa&password=qa&type=m3u_plus&output=ts\n")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    server.state = State(args.directory, stats, control, max(0, args.extra_channels), args.idle_first)
    print(json.dumps({"status": "listening_local_only", "port": args.port, "syntheticOnly": True}), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
