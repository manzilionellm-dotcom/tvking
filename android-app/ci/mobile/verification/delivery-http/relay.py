"""Serve exactly the verified APK on runner loopback. Do not expose paths, credentials or logs."""
import json
import shutil
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

apk, ready, receipt = map(Path,sys.argv[1:4])
port = int(sys.argv[4])

class Relay(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_GET(self):
        if self.path != "/candidate.apk":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type","application/vnd.android.package-archive")
        self.send_header("Content-Length",str(apk.stat().st_size))
        self.send_header("Connection","close")
        self.end_headers()
        with apk.open("rb") as stream:
            shutil.copyfileobj(stream,self.wfile,length=256*1024)
        self.wfile.flush()
        receipt.write_text(json.dumps({"loopback_only":True,"method":"GET","status":200,"bytes_served":apk.stat().st_size}))

with HTTPServer(("127.0.0.1",port),Relay) as service:
    ready.touch()
    service.serve_forever()
