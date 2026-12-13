#!/usr/bin/env python3
"""Fixtures locales autorisées, avec un seul téléchargement M3U retenu.

La retenue sert à exercer la vraie UI pendant un réseau lent. Elle ne touche
ni au binaire Android ni à un service extérieur. Les autres fichiers sont
servis normalement, y compris les fixtures du benchmark.
"""

import argparse
import functools
import http.server
import threading
import os
import time
from pathlib import Path
from urllib.parse import urlsplit


class Handler(http.server.SimpleHTTPRequestHandler):
    release_file = None
    accounting_lock = threading.Lock()
    transfer_number = 0

    def send_fixture(self, source, outputfile):
        # Compteur HTTP côté serveur. Un octet remis au socket n'est
        # ni un octet décodé ni une preuve de mouvement à l'écran.
        cls = type(self)
        with cls.accounting_lock:
            cls.transfer_number += 1
            request = cls.transfer_number
        stats = self.release_file.parent / "sports-progress"
        sent = 0
        due = 0
        previous = 0
        def snapshot():
            with cls.accounting_lock, stats.open("a") as log:
                print(time.monotonic_ns(), request, sent, file=log)
        try:
            while chunk := source.read(65536):
                outputfile.write(chunk)
                sent += len(chunk)
                now = time.monotonic()
                if now >= due or previous < 2**31 <= sent:
                    snapshot()
                    due = now + 5
                previous = sent
        finally:
            snapshot()

    def do_GET(self):
        path = urlsplit(self.path).path
        # Une vraie réponse HTTP, jamais une erreur injectée dans l'APK.
        # Le chemin est réservé à la source dédiée d'erreur d'aperçu.
        # Indisponibilité locale bornée à la vérification de Réessayer.
        if path == "/direct.ts" and (self.release_file.parent/"qa-withhold-direct").exists():
            self.send_error(503, "QA source temporarily unavailable")
            return
        if path == "/preview-unavailable.ts":
            self.send_error(404, "Authorized QA preview fixture unavailable")
            return
        # Source « en panne » tant que le test ne l'a pas rétablie : 503 réel,
        # pour éprouver « Réessayer » et la liste précédente conservée.
        if path == "/emotion-flaky.m3u" and not self.flaky_release().exists():
            print("FLAKY_SOURCE_503", flush=True)
            self.send_error(503, "Authorized QA source temporarily unavailable")
            return
        if path.startswith("/throttled/"):
            self.throttled(path[len("/throttled/"):])
            return
        super().do_GET()

    def flaky_release(self):
        return self.release_file.parent / "flaky-source-release"

    def throttled(self, name):
        # Connexion lente RÉELLE (≈ 20 Ko/s, ≈ 20 s pour 411 Ko) sur une grande
        # liste locale : l'app reçoit les octets au fil de l'eau. À 60 Ko/s, la
        # progression ne restait visible que ≈ 6 s, moins que deux lectures
        # UIAutomator sur l'émulateur : l'essai 8 a vu « Liste prête » trop tôt.
        source = Path(self.directory) / name
        if "/" in name or not source.is_file():
            self.send_error(404, "Unknown throttled fixture")
            return
        data = source.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "audio/x-mpegurl")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        print("THROTTLED_SOURCE_STARTED", name, len(data), flush=True)
        for start in range(0, len(data), 2000):
            self.wfile.write(data[start:start + 2000])
            self.wfile.flush()
            time.sleep(0.1)
        print("THROTTLED_SOURCE_COMPLETED", name, flush=True)

    def copyfile(self, source, outputfile):
        if urlsplit(self.path).path == "/sports.ts" and os.getenv("EMOTION_FOCUS_TEST") == "long":
            return self.send_fixture(source, outputfile)
        if urlsplit(self.path).path != "/emotion-authorized.m3u":
            return super().copyfile(source, outputfile)
        outputfile.write(source.read(32))
        outputfile.flush()
        print("SLOW_SOURCE_STARTED", flush=True)
        deadline = time.monotonic() + 80
        heartbeat = time.monotonic()
        while not self.release_file.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
            if time.monotonic() - heartbeat >= 1:
                outputfile.write(source.read(1))
                outputfile.flush()
                heartbeat = time.monotonic()
        print("SLOW_SOURCE_RELEASED" if self.release_file.exists()
              else "SLOW_SOURCE_SAFETY_TIMEOUT", flush=True)
        super().copyfile(source, outputfile)
        outputfile.flush()
        print("SLOW_SOURCE_COMPLETED", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", required=True)
    parser.add_argument("--release-file", required=True, type=Path)
    args = parser.parse_args()
    Handler.release_file = args.release_file
    args.release_file.unlink(missing_ok=True)
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 18472), functools.partial(Handler, directory=args.directory))
    server.serve_forever()

