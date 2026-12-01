"""Origine et CDN locaux, redirection 302 et au plus un flux TS admis."""
import http.server
import json
import os
import pathlib
import re
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

from serve import Gate, Provider

media=pathlib.Path(os.environ["OPTICAL_MEDIA"])
media.mkdir(parents=True,exist_ok=True)
log=(pathlib.Path(os.environ["BENCH_EVIDENCE"])/"ts-sessions.jsonl").open("a",buffering=1)
mutex=threading.Lock()
active={}
sequence=0


def emit(kind, channel, **facts):
    log.write(json.dumps(dict(kind=kind, channel=channel, at_ns=time.monotonic_ns(), **facts))+"\n")


def closed(sock):
    readable,_,_=select.select([sock],[],[],0)
    if not readable:return False
    try:return sock.recv(1,socket.MSG_PEEK | socket.MSG_DONTWAIT)==b""
    except BlockingIOError:return False
    except OSError:return True


class Origin(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass
    def do_GET(self):
        path=urllib.parse.urlsplit(self.path).path
        if path in ("/list.m3u","/get.php"):
            rows=["#EXTM3U"]
            for i in range(1,5):
                rows += [f'#EXTINF:-1 group-title="Group {1+(i-1)%2}",Bench {i:05d} - CH {i:02d}',f"http://127.0.0.1:18223/watch/{i}.ts"]
            data=("\n".join(rows)+"\n").encode()
            self.send_response(200); self.send_header("Content-Type","audio/x-mpegurl")
        elif m:=re.fullmatch(r"/(?:watch/([1-4])\.ts|media/([1-4])/live\.m3u8)",path):
            ch=int(m[1] or m[2])
            with mutex:emit("redirect",ch)
            self.send_response(302)
            self.send_header("Location",f"http://127.0.0.1:18225/stream/{ch}.ts")
            data=b""
        elif path in ("/health","/xmltv.php"):
            with urllib.request.urlopen("http://127.0.0.1:18226"+path,timeout=5) as r:
                data=r.read()
                self.send_response(200); self.send_header("Content-Type",r.headers["Content-Type"])
        else:
            self.send_error(404)
            return
        self.send_header("Content-Length",str(len(data))); self.end_headers(); self.wfile.write(data)


class Cdn(Provider):
    def log_message(self,*args):pass
    def log_request(self,*args):pass
    def do_GET(self):
        global sequence
        m=re.fullmatch(r"/stream/([1-4])\.ts",self.path)
        if not m:return self.send_error(404)
        ch=int(m[1])
        with mutex:
            for n,s in list(active.items()):
                if closed(s):
                    emit("peer_closed",ch,session=n)
                    del active[n]
            if active:
                emit("rejected_overlap",ch,admitted_active=len(active),attempted=len(active)+1)
                return self.send_error(429)
            sequence+=1
            n=sequence
            active[n]=self.connection
            emit("opened",ch,session=n,admitted_active=len(active))
        try:
            self.transport_stream(ch)
        finally:
            with mutex:
                active.pop(n,None)
                emit("ended",ch,session=n,admitted_active=len(active))


def main():
    encoder=subprocess.Popen([sys.executable,"serve.py","--count","4","--channels","4","--root",str(media),"--port","18226","--control-port","18227"])
    def stop(*args):
        raise SystemExit
    signal.signal(signal.SIGTERM,stop)
    cdn=http.server.ThreadingHTTPServer(("127.0.0.1",18225),Cdn)
    cdn.root=media
    cdn.gate=Gate(media/"cdn-gate.jsonl")
    threading.Thread(target=cdn.serve_forever,daemon=True).start()
    try:
        http.server.ThreadingHTTPServer(("127.0.0.1",18223),Origin).serve_forever()
    finally:
        encoder.terminate(); encoder.wait()
if __name__=="__main__":main()
