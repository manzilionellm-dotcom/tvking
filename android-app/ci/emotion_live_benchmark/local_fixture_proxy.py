#!/usr/bin/env python3
"""Proxy d'émulateur : seul le TCP vers les mires locales peut sortir.

Aucune résolution DNS, aucun transfert externe, aucune URL ni corps conservé.
Le proxy de l'émulateur ne prend pas en charge UDP : ce programme ne prétend
donc pas isoler tout le réseau Android. Les mires sont aussi joignables par
adb reverse, qui reste le chemin de mesure identique avant/après.
"""

import argparse
import json
import select
import socket
import socketserver
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit


class State:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.data = {"started_unix": time.time(), "denied_connections": 0,
                     "denied_documentation_probes": 0,
                     "allowed_fixture_connections": 0, "malformed_requests": 0,
                     "upstream_failures": 0, "external_forwarding_enabled": False,
                     "udp_controlled": False, "allowed_ports": [18472, 18474]}
        self.record(None)

    def record(self, key):
        with self.lock:
            if key:
                self.data[key] += 1
            if self.path:
                temporary = self.path.with_suffix(".tmp")
                temporary.write_text(json.dumps(self.data, indent=2)+"\n")
                temporary.replace(self.path)


def permitted_target(authority):
    """Strictly parse an authority. Even allowed names never use DNS."""
    try:
        parsed = urlsplit("//"+authority)
        if (parsed.username is not None or parsed.password is not None or
                parsed.path or parsed.query or parsed.fragment or
                parsed.hostname not in ("127.0.0.1", "localhost", "10.0.2.2") or
                parsed.port not in (18472, 18474)):
            return None
        return ("127.0.0.1", parsed.port)
    except ValueError:
        return None


class Handler(socketserver.BaseRequestHandler):
    def deny(self, documentation_probe=False):
        self.server.state.record("denied_connections")
        if documentation_probe:
            self.server.state.record("denied_documentation_probes")
        self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")

    def handle(self):
        peer = self.request
        peer.settimeout(4)
        upstream = None
        try:
            buffer = b""
            while b"\r\n\r\n" not in buffer:
                chunk = peer.recv(4096)
                if not chunk:
                    return
                buffer += chunk
                if len(buffer) > 32768:
                    self.server.state.record("malformed_requests")
                    return
            header, trailing = buffer.split(b"\r\n\r\n", 1)
            first, _, rest = header.partition(b"\r\n")
            method, authority, version = first.decode("ascii", errors="strict").split(" ", 2)
            if version not in ("HTTP/1.0", "HTTP/1.1"):
                self.deny()
                return
            forwarded = None
            if method == "CONNECT":
                target = permitted_target(authority)
            elif method in ("GET", "HEAD"):
                parsed = urlsplit(authority)
                target = permitted_target(parsed.netloc) if parsed.scheme == "http" else None
                # The destination remains fixed localhost even with an odd Host header.
                relative = parsed.path or "/"
                if parsed.query:
                    relative += "?"+parsed.query
                forwarded = (method+" "+relative+" "+version+"\r\n").encode("ascii")+rest+b"\r\n\r\n"
            else:
                target = None
            if target is None:
                self.deny(documentation_probe=method == "CONNECT" and authority == "192.0.2.1:443")
                return
            # This is the only upstream connection in the implementation. target
            # can only be literal 127.0.0.1 and one of the two fixture ports.
            upstream = socket.create_connection(target, timeout=4)
            self.server.state.record("allowed_fixture_connections")
            if method == "CONNECT":
                peer.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            else:
                upstream.sendall(forwarded)
            if trailing:
                upstream.sendall(trailing)
            peer.settimeout(None)
            upstream.settimeout(None)
            sockets = [peer, upstream]
            while True:
                readable, _, _ = select.select(sockets, [], [], 30)
                if not readable:
                    return
                for source in readable:
                    chunk = source.recv(65536)
                    if not chunk:
                        return
                    destination = upstream if source is peer else peer
                    destination.sendall(chunk)
        except (ValueError, UnicodeError):
            self.server.state.record("malformed_requests")
        except (OSError, TimeoutError):
            self.server.state.record("upstream_failures")
        finally:
            if upstream is not None:
                upstream.close()


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18479)
    parser.add_argument("--stats", type=Path, required=True)
    args = parser.parse_args()
    args.stats.parent.mkdir(parents=True, exist_ok=True)
    with Server(("127.0.0.1", args.port), Handler) as server:
        server.state = State(args.stats)
        print("LOCAL_FIXTURE_PROXY_READY", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
