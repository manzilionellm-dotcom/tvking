"""Start the synthetic provider on a private interface; HTTP faults use a separate loopback control socket."""
import argparse
import datetime as dt
import json
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

class Gate:
    def __init__(self, path):
        self.lock=threading.Lock()
        self.blocked=False
        self.sockets=set()
        self.events=path.open("a", buffering=1)

    def cut(self, duration):
        with self.lock:
            if self.blocked:
                return False
            self.blocked=True
            for conn in list(self.sockets):
                try:
                    conn.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            self.record("blocked",duration)
        threading.Timer(duration,self.restore,args=(duration,)).start()
        return True

    def record(self, state, duration):
        self.events.write(json.dumps(dict(state=state,planned_s=duration,monotonic_ns=time.monotonic_ns(),
                                          utc_ns=time.time_ns()))+"\n")

    def restore(self,duration):
        with self.lock:
            self.blocked=False
            self.record("restored",duration)

class Control(BaseHTTPRequestHandler):
    def do_POST(self):
        found=re.fullmatch(r"/cut/(5|15|60)",self.path)
        if not found:
            self.send_error(404)
            return
        self.send_response(202 if self.server.gate.cut(int(found[1])) else 409)
        self.end_headers()

class Provider(BaseHTTPRequestHandler):
    def log_request(self,code="-",size="-"):
        # Retain endpoint type and media path only. Never log query arguments.
        path=urlsplit(self.path).path
        if not re.fullmatch(r"/(?:media/[1-6]/live(?:[0-9]+\.ts|\.m3u8)|health|list\.m3u|xmltv\.php|player_api\.php|get\.php|(?:live/)?bench/bench/[0-9]+\.(?:m3u8|ts))",path):
            unknown=re.fullmatch(r"/(live/)?([^/]+)/([^/]+)/(\d+)(?:\.(ts|m3u8))?",path)
            if unknown:
                prefix,username,password,_,ext=unknown.groups()
                path="/diagnostic/"+("live/" if prefix else "bare/")+("fixture-user/" if username=="bench" else "other-user/")+("fixture-pass/" if password=="bench" else "other-pass/")+(ext or "no-extension")
            else: path="/other"
        with self.server.gate.lock:
            self.server.requests.write(json.dumps(dict(path=path,status=int(code),monotonic_ns=time.monotonic_ns()))+"\n")

    def log_message(self,*args):
        pass

    def reply(self, body, mime):
        if isinstance(body,str):
            body=body.encode()
        self.send_response(200)
        self.send_header("Content-Type",mime)
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def media(self,file):
        gate=self.server.gate
        with gate.lock:
            if gate.blocked:
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            gate.sockets.add(self.connection)
        try:
            if not file.is_file():
                self.send_error(404)
                return
            self.reply(file.read_bytes(),"video/mp2t" if file.suffix==".ts" else "application/vnd.apple.mpegurl")
        except OSError:
            pass
        finally:
            with gate.lock:
                gate.sockets.discard(self.connection)

    def transport_stream(self, channel):
        # Xtream players may explicitly choose TS. Deliver actual MPEG-TS bytes
        # and follow the same live encoder rather than redirecting to HLS text.
        gate=self.server.gate
        with gate.lock:
            if gate.blocked:
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            gate.sockets.add(self.connection)
        folder=self.server.root/str(channel)
        try:
            index=folder/"live.m3u8"
            if not index.is_file(): return self.send_error(503)
            self.send_response(200)
            self.send_header("Content-Type","video/mp2t")
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            last=None
            while True:
                names=re.findall(r"^live([0-9]+)\.ts$",index.read_text(),re.M)
                available=sorted(int(n) for n in names)
                if last is None and available: last=available[max(0,len(available)-2)]-1
                for n in available:
                    if last is None or n<=last: continue
                    self.wfile.write((folder/f"live{n}.ts").read_bytes())
                    self.wfile.flush()
                    last=n
                with gate.lock:
                    if gate.blocked: return
                time.sleep(.15)
        except OSError:
            pass
        finally:
            with gate.lock: gate.sockets.discard(self.connection)

    def do_GET(self):
        req=urlsplit(self.path)
        path=req.path
        params=parse_qs(req.query)
        s=self.server
        base=s.public
        count=s.count
        ch=lambda i: (i-1)%s.channels+1
        cat=lambda i: 1+(i-1)%min(s.channels//2,919)
        name=lambda i: f"Bench {i:05d} - CH {ch(i):02d}"
        match=re.fullmatch(r"/media/(\d+)/(live\.m3u8|live\d+\.ts)",path)
        if match and 1<=int(match[1])<=s.channels:
            return self.media(s.root/match[1]/match[2])
        item=re.fullmatch(r"/(?:live/)?bench/bench/(\d+)\.(?:m3u8|ts)",path)
        if item and 1<=int(item[1])<=count:
            if path.endswith(".ts"): return self.transport_stream(ch(int(item[1])))
            self.send_response(302)
            self.send_header("Location",f"{base}/media/{ch(int(item[1]))}/live.m3u8")
            self.end_headers()
            return
        if path=="/health":
            return self.reply("BENCH_HEALTH","text/plain")
        if path in ("/list.m3u","/get.php"):
            rows=[f'#EXTM3U url-tvg="{base}/xmltv.php"']
            for i in range(1,count+1):
                url=(f"{base}/live/bench/bench/{i}.m3u8" if count>s.channels else f"{base}/media/{ch(i)}/live.m3u8")
                rows += [f'#EXTINF:-1 tvg-id="bench{i}" group-title="Group {cat(i)}",{name(i)}',url]
            return self.reply("\n".join(rows)+"\n","audio/x-mpegurl")
        if path=="/xmltv.php":
            now=dt.datetime.now(dt.timezone.utc).replace(minute=0,second=0,microsecond=0)
            fmt=lambda t:t.strftime("%Y%m%d%H%M%S +0000")
            channels=(f'<channel id="bench{i}"><display-name>{name(i)}</display-name></channel>' for i in range(1,count+1))
            programs=(f'<programme channel="bench{i}" start="{fmt(now)}" stop="{fmt(now+dt.timedelta(hours=6))}"><title>{name(i)} test</title></programme>' for i in range(1,count+1))
            return self.reply("<tv>"+"".join(channels)+"".join(programs)+"</tv>","application/xml")
        if path=="/player_api.php":
            if params.get("username")!=["bench"] or params.get("password")!=["bench"]:
                return self.reply(json.dumps(dict(user_info=dict(auth=0,status="Disabled"))),"application/json")
            action=params.get("action",[""])[0]
            category=params.get("category_id",[""])[0]
            if action=="get_live_categories":
                body=[dict(category_id=str(i),category_name=f"Group {i}",parent_id=0) for i in range(1,s.channels//2+1)]
            elif action=="get_live_streams":
                body=[dict(num=i,name=name(i),stream_type="live",stream_id=i,stream_icon="",
                           epg_channel_id=f"bench{i}",category_id=str(cat(i)),direct_source=f"{base}/media/{ch(i)}/live.m3u8",
                           tv_archive=0,is_adult="0") for i in range(1,count+1) if not category or str(cat(i))==category]
            elif action:
                body=[]
            else:
                uri=urlsplit(base)
                body=dict(user_info=dict(username="bench",password="bench",auth=1,status="Active",
                                         allowed_output_formats=["m3u8"]),server_info=dict(url=uri.hostname,
                                         port=str(uri.port or 80),server_protocol="http",timezone="UTC"))
            return self.reply(json.dumps(body),"application/json")
        self.send_error(404)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--bind",default="127.0.0.1")
    p.add_argument("--port",default=18223,type=int)
    p.add_argument("--control-port",default=18224,type=int)
    p.add_argument("--public",default="http://127.0.0.1:18223")
    p.add_argument("--count",type=int,choices=(4,6,5000,20000),default=6)
    p.add_argument("--channels",type=int,choices=(4,6),default=6)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=True)
    server=ThreadingHTTPServer((a.bind,a.port),Provider)
    control=ThreadingHTTPServer(("127.0.0.1",a.control_port),Control)
    server.root,server.public,server.count,server.channels=a.root,a.public.rstrip("/"),a.count,a.channels
    control.gate=server.gate=Gate(a.root/"network.jsonl")
    server.requests=(a.root/"requests.jsonl").open("a",buffering=1)
    threading.Thread(target=control.serve_forever,daemon=True).start()
    children=[]
    def stop(*args):
        raise SystemExit
    signal.signal(signal.SIGTERM,stop)
    try:
        for i in range(1,a.channels+1):
            children.append(subprocess.Popen([sys.executable,str(Path(__file__).with_name("source.py")),str(a.root/str(i)),str(i)]))
        server.serve_forever()
    finally:
        for proc in children:
            proc.terminate()
        for proc in children:
            proc.wait()
        control.server_close()
        server.server_close()
