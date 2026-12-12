#!/usr/bin/env python3
"""Deux entrées M3U portant les mêmes métadonnées et deux vraies mires."""

import argparse
from pathlib import Path
from urllib.parse import urlsplit

from witness_server import Handler, State, ThreadingHTTPServer, write_json


class VariantHandler(Handler):
    def do_GET(self):
        if urlsplit(self.path).path == "/variants.m3u":
            origin = f"http://127.0.0.1:{self.server.server_port}"
            text = "#EXTM3U\n"
            for identity in (1, 2):
                text += '#EXTINF:-1 tvg-id="qa.same-id" group-title="QA Variants",QA Variant\n'
                text += f"{origin}/live/qa/qa/{identity}.ts\n"
            self.small(text.encode(), "audio/x-mpegurl")
            return
        return super().do_GET()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--media-directory", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18474)
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    (args.directory / "playlist-url.txt").write_text(f"http://127.0.0.1:{args.port}/variants.m3u\n")
    write_json(args.directory / "control.json", {"offline": False})
    server = ThreadingHTTPServer(("127.0.0.1", args.port), VariantHandler)
    server.daemon_threads = True
    server.state = State(args.media_directory, args.directory / "server-stats.json", args.directory / "control.json")
    server.serve_forever()
