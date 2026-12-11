#!/usr/bin/env python3
"""Fixtures locales autorisées, avec un seul téléchargement M3U retenu.

La retenue sert à exercer la vraie UI pendant un réseau lent. Elle ne touche
ni au binaire Android ni à un service extérieur. Les autres fichiers sont
servis normalement, y compris les fixtures du benchmark.
"""

import argparse
import functools
import http.server
import time
from pathlib import Path
from urllib.parse import urlsplit


class Handler(http.server.SimpleHTTPRequestHandler):
    release_file = None

    def do_GET(self):
        # Une vraie réponse HTTP, jamais une erreur injectée dans l'APK.
        # Le chemin est réservé à la source dédiée d'erreur d'aperçu.
        if urlsplit(self.path).path == "/preview-unavailable.ts":
            self.send_error(404, "Authorized QA preview fixture unavailable")
            return
        super().do_GET()

    def copyfile(self, source, outputfile):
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
