#!/usr/bin/env python3
"""Listes synthétiques locales, avec débit contrôlé pour l'observation Android.

Aucune source fournisseur : seules les mires originales du helper commun
peuvent être lues. Les contrôles et les preuves restent dans le dossier local.
Le nombre d'octets est celui des écritures socket réussies, pas une preuve de
réception par l'application ; le robot doit observer sa progression à l'écran.
"""

import argparse
import importlib.util
import json
import os
import re
import socket
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


# Import du vrai helper partagé, sans copie ni modification de ses mires.
COMMON = Path(__file__).resolve().parents[1] / "emotion_consolidation" / "qa"
SPEC = importlib.util.spec_from_file_location(
    "emotion_release_witness", COMMON / "witness_server.py")
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("common_witness_helper_unavailable")
WITNESS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WITNESS)

LARGE_CHANNELS = 25000
FIRST_BYTES = 256 * 1024
SECOND_BYTES = 768 * 1024
BLOCK_BYTES = 64 * 1024
GATE_SECONDS = 60
RESPONSE_SECONDS = 90
PACE_SECONDS = .075


def playlist(port, entries):
    lines = ["#EXTM3U"]
    for identifier, name, group, epg in entries:
        lines.extend([
            f'#EXTINF:-1 tvg-id="{epg}" group-title="{group}",{name}',
            f"http://127.0.0.1:{port}/live/qa/qa/{identifier}.ts",
        ])
    return ("\n".join(lines) + "\n").encode("utf-8")


class Fixture:
    def __init__(self, directory, port):
        self.control = directory / "fixture-control.json"
        self.path = directory / "fixture-state.json"
        self.lock = threading.Lock()
        self.started = time.monotonic_ns()
        self.data = {
            "ready": False, "syntheticOnly": True,
            "smallChannels": 3, "largeChannels": LARGE_CHANNELS,
            "requestCounts": {"small": 0, "large": 0, "invalid": 0},
            "smallRequests": [], "largeRequests": [], "invalidRequests": [],
            "gateTimeoutSeconds": GATE_SECONDS,
            "responseTimeoutSeconds": RESPONSE_SECONDS,
            "progressMeasurement": "bytes successfully written to the local socket; app receipt must be observed separately",
        }
        WITNESS.write_json(self.control, {
            "largeStage": 0, "invalidRelease": False,
        })
        self.small = playlist(port, [
            (3, "QA Idle", "Emotion Witness", "qa.3"),
            (2, "QA Witness B", "Emotion Witness", "qa.2"),
            (1, "QA Witness A", "Emotion Witness", "qa.1"),
        ])
        self.large = playlist(port, [
            (i + 3, f"QA Bulk {i:05d}", f"QA Group {(i-1)//50+1:03d}", f"qa.bulk.{i}")
            for i in range(1, LARGE_CHANNELS + 1)
        ])
        # Ni URL, ni #EXTINF, ni #EXTM3U : zéro chaîne valide, même partielle.
        self.invalid = ("INVALID SYNTHETIC CATALOGUE\n" * 4096).encode("ascii")
        self._save()

    def _save(self):
        WITNESS.write_json(self.path, self.data)

    def ready(self):
        with self.lock:
            self.data["ready"] = True
            self._save()

    def begin(self, kind, size, method):
        with self.lock:
            self.data["requestCounts"][kind] += 1
            row = {
                "id": self.data["requestCounts"][kind], "method": method,
                "startedMonotonicNs": time.monotonic_ns(),
                "bytesSent": 0, "totalBytes": size,
                "phase": "headers", "incomplete": True,
                "complete": False, "timedOut": False,
                "samples": [],
            }
            self.data[kind + "Requests"].append(row)
            self._save()
            return row

    def update(self, row, **fields):
        with self.lock:
            row.update(fields)
            row["lastMonotonicNs"] = time.monotonic_ns()
            row["samples"].append({
                "monotonicNs": row["lastMonotonicNs"],
                "bytesSent": row["bytesSent"], "phase": row["phase"],
            })
            self._save()

    def controls(self):
        try:
            data = json.loads(self.control.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            # Un fichier momentanément incomplet ne libère jamais une étape.
            return {}


class ControlledTimeout(Exception):
    pass


class Handler(WITNESS.Handler):
    def _await_gate(self, row, deadline, predicate, phase):
        fixture = self.server.fixture
        fixture.update(row, phase=phase)
        gate_deadline = min(deadline, time.monotonic() + GATE_SECONDS)
        while time.monotonic() < gate_deadline:
            if predicate(fixture.controls()):
                return
            time.sleep(.05)
        raise ControlledTimeout()

    def _write_until(self, row, body, stop, deadline, paced=False):
        fixture = self.server.fixture
        while row["bytesSent"] < stop:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ControlledTimeout()
            self.connection.settimeout(min(5, remaining))
            offset = row["bytesSent"]
            end = min(offset + BLOCK_BYTES, stop)
            self.wfile.write(body[offset:end])
            self.wfile.flush()
            fixture.update(row, bytesSent=end, phase="sending")
            if paced:
                time.sleep(min(PACE_SECONDS, max(0, deadline - time.monotonic())))

    def _catalogue(self, kind, body):
        fixture = self.server.fixture
        row = fixture.begin(kind, len(body), self.command)
        deadline = time.monotonic() + RESPONSE_SECONDS
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "audio/x-mpegurl")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command == "HEAD":
                fixture.update(row, phase="head_complete", incomplete=False,
                               complete=False, bodyRequested=False)
                return
            if kind == "large":
                self._write_until(row, body, min(FIRST_BYTES, len(body)), deadline)
                self._await_gate(row, deadline,
                    lambda c: type(c.get("largeStage")) is int and c["largeStage"] >= 1,
                    "waiting_stage_1")
                self._write_until(row, body, min(SECOND_BYTES, len(body)), deadline)
                self._await_gate(row, deadline,
                    lambda c: type(c.get("largeStage")) is int and c["largeStage"] >= 2,
                    "waiting_stage_2")
                self._write_until(row, body, len(body), deadline, paced=True)
            elif kind == "invalid":
                self._write_until(row, body, min(8192, len(body)), deadline)
                self._await_gate(row, deadline,
                    lambda c: c.get("invalidRelease") is True,
                    "waiting_invalid_release")
                self._write_until(row, body, len(body), deadline)
            else:
                self._write_until(row, body, len(body), deadline)
            fixture.update(row, phase="complete", incomplete=False,
                           complete=True, finishedMonotonicNs=time.monotonic_ns())
        except (ControlledTimeout, socket.timeout):
            fixture.update(row, phase="timeout", timedOut=True,
                           failure="controlled_response_timeout")
        except (BrokenPipeError, ConnectionResetError, OSError):
            fixture.update(row, phase="client_disconnected",
                           failure="local_client_disconnected")

    def do_GET(self):
        path = urlsplit(self.path).path
        fixture = self.server.fixture
        if path == "/small.m3u":
            self._catalogue("small", fixture.small)
        elif path == "/large.m3u":
            self._catalogue("large", fixture.large)
        elif path == "/invalid.m3u":
            self._catalogue("invalid", fixture.invalid)
        elif path == "/player_api.php" or re.fullmatch(r"/live/qa/qa/[0-9]+\.ts", path):
            # Auth synthétique utile au contrôle du proxy ; média issu des
            # deux seules mires locales. Le helper refuse le chevauchement.
            super().do_GET()
        else:
            self.small(b"", "text/plain", 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # Pas de traceback contenant chemin, ligne HTTP ou en-têtes.
        with self.fixture.lock:
            self.fixture.data["handlerErrors"] = self.fixture.data.get("handlerErrors", 0) + 1
            self.fixture._save()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18472)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise SystemExit("invalid_local_fixture_port")
    os.umask(0o077)
    args.directory.mkdir(parents=True, exist_ok=True)
    WITNESS.generate(args.directory)
    # L'écoute se limite au loopback. adb reverse est géré par le lanceur.
    server = Server(("127.0.0.1", args.port), Handler)
    media_control = args.directory / "media-control.json"
    WITNESS.write_json(media_control, {"offline": False})
    server.state = WITNESS.State(args.directory,
        args.directory / "server-stats.json", media_control,
        extra_channels=LARGE_CHANNELS, idle_first=True)
    server.fixture = Fixture(args.directory, args.port)
    server.fixture.ready()
    print(json.dumps({"status": "listening_local_only", "port": args.port,
                      "syntheticOnly": True, "largeChannels": LARGE_CHANNELS}), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
