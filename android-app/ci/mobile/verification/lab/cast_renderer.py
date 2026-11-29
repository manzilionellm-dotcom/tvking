"""Loopback-only UPnP MediaRenderer. PLAYING requires two decoded counter values."""
import html
import os
import http.server
import re
import subprocess
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET

from media_fixture import make_clip, witness

PORT = 18751
BASE = f"http://127.0.0.1:{PORT}"
SERVICE = "urn:schemas-upnp-org:service:AVTransport:1"
DESC = f"""<root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<deviceType>urn:schemas-upnp-org:device:MediaRenderer:1</deviceType>
<friendlyName>7 MOTION LAB Renderer</friendlyName><manufacturer>LAB</manufacturer>
<modelName>Software FFmpeg receiver</modelName><UDN>uuid:sevenmotion-local-lab</UDN>
<serviceList><service><serviceType>{SERVICE}</serviceType><serviceId>urn:upnp-org:serviceId:AVTransport</serviceId>
<controlURL>/av</controlURL><eventSubURL>/events</eventSubURL><SCPDURL>/service.xml</SCPDURL>
</service></serviceList></device></root>"""
PNG_END = b"IEND\xaeB\x60\x82"


class Renderer:
    def __init__(self, root):
        self.root = root
        self.events = []
        self.lock = threading.RLock()
        self.active = set()
        self.next_id = 0
        self.proc = None
        self.uri = ""
        self.state = "STOPPED"
        self.last = None
        self.server = None

    def emit(self, event, **fields):
        with self.lock: self.events.append(dict(event=event,t=time.monotonic(),**fields))

    def stop(self):
        proc,self.proc = self.proc,None
        if proc:
            proc.terminate()
            try: proc.wait(timeout=2)
            except subprocess.TimeoutExpired: proc.kill(); proc.wait()
        self.state = "STOPPED"
        self.last = None

    def test_uri(self, uri):
        from urllib.parse import urlsplit
        if re.fullmatch(re.escape(BASE)+r"/[AB]\.(?:ts|mp4)",uri):
            self.emit("accepted-source",path="direct-fixture")
            return uri
        parsed=urlsplit(uri)
        if parsed.scheme!="http" or not parsed.port or parsed.port<1024 or parsed.username or parsed.password or parsed.query:
            return None
        # The device's own HTTP relay is also a legitimate DLNA strategy. Keep its token private;
        # restrict the mapping to the actual lab emulator and its real public relay route.
        ips=subprocess.check_output(["adb","shell","ip","-o","-4","addr","show"],text=True)
        if parsed.hostname not in re.findall(r"\binet (\d+\.\d+\.\d+\.\d+)/",ips):return None
        if not re.fullmatch(r"/(?:relay/[0-9a-zA-Z_-]{1,140}\.(?:mp4|ts|mkv)|hls/[0-9a-zA-Z_-]{1,140}\.m3u8)",parsed.path):return None
        port=subprocess.check_output(["adb","forward","tcp:0","tcp:"+str(parsed.port)],text=True).strip()
        if not port.isdigit():return None
        self.emit("accepted-source",path="emulator-phone-relay")
        return "http://127.0.0.1:"+port+parsed.path

    def play(self):
        self.stop()
        # Test-only allowlist: the renderer never fetches a URL outside its own fixture.
        if not self.uri:return False
        proc = subprocess.Popen(["ffmpeg","-nostdin","-v","error","-probesize","75000","-analyzeduration","300000",
                                 "-re","-user_agent","SevenMotionReceiver",
                                 "-i",self.uri,"-map","0:v:0","-vf","fps=4,scale=512:288","-threads","1",
                                 "-f","image2pipe","-c:v","png","pipe:1"],
                                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        self.proc=proc
        self.state="TRANSITIONING"
        def decode():
            data=b""; prior=None
            for block in iter(lambda:proc.stdout.read1(16384),b""):
                data+=block
                while (end:=data.find(PNG_END))>=0:
                    frame,data=data[:end+len(PNG_END)],data[end+len(PNG_END):]
                    obs=witness(frame)
                    if self.proc is not proc or not obs: continue
                    if prior and prior[0]==obs[0] and prior[1]!=obs[1]:
                        self.state="PLAYING"
                        self.last=obs
                        self.emit("receiver-frame",letter=obs[0],frame=obs[1])
                    prior=obs
            proc.stdout.close()
        threading.Thread(target=decode,daemon=True).start()
        return True

    def __enter__(self):
        owner=self
        for c in "AB": make_clip(self.root,c)
        movie=owner.root/'archive-A.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-stream_loop','-1','-i',str(owner.root/'A.mp4'),'-t','124','-c','copy','-movflags','+faststart',str(movie)],check=True)
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args): pass

            def reply(self,data,kind="text/xml",code=200,extra=()):
                self.send_response(code); self.send_header("Content-Type",kind); self.send_header("Content-Length",len(data))
                for k,v in extra: self.send_header(k,v)
                self.end_headers()
                if self.command!="HEAD": self.wfile.write(data)

            def do_GET(self):
                path=urllib.parse.urlsplit(self.path).path
                if path in ("/logo-A.png","/logo-B.png","/logo-movie.png"):
                    from poster_probe import cover
                    owner.emit("fixture-artwork",kind=path[6:-4])
                    return self.reply(cover({"/logo-A.png":"movie","/logo-B.png":"series","/logo-movie.png":"castfilm"}[path]),"image/png")
                if path=="/device.xml": owner.emit("description"); return self.reply(DESC.encode())
                if path=="/catalog.m3u":
                    text="#EXTM3U\n"+''.join(f'#EXTINF:-1 group-title="LABGROUP",LAB{c}\n{BASE}/{c}.ts\n' for c in "AB")
                    text += f'#EXTINF:-1 group-title="Films",LABMOVIE\n{BASE}/A.mp4\n'
                    return self.reply(text.encode(),"application/vnd.apple.mpegurl")
                match=re.fullmatch(r"/([AB])\.(ts|mp4)",path)
                if not match: return self.send_error(404)
                channel,ext=match.groups()
                kind="video/mp2t" if ext=="ts" else "video/mp4"
                src=movie if ext=='mp4' and channel=='A' else owner.root/(channel+".mp4")
                rng=self.headers.get('Range','')
                if ext=='mp4':
                    size=src.stat().st_size
                    parsed=re.fullmatch(r'bytes=(\d+)-(\d*)',rng) if rng else None
                    lo=int(parsed[1]) if parsed else 0
                    hi=min(size-1,int(parsed[2])) if parsed and parsed[2] else size-1
                    if lo>hi or lo>=size or (rng and parsed is None):
                        self.send_error(416);return
                    if self.command=='HEAD':
                        self.send_response(200);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(size));self.send_header('Accept-Ranges','bytes');self.end_headers();return
                if self.command=="HEAD": return self.reply(b"",kind)
                actor="receiver" if self.headers.get("User-Agent","").startswith("SevenMotionReceiver") else "phone"
                bounded=re.fullmatch(r"bytes=0-(\d+)",self.headers.get("Range",""))
                if ext=='mp4':
                    # This implements two distinct upstream policies. Only the exact one-byte
                    # classification probe may be served in parallel in the second trial.
                    policy=os.environ['SEVEN_FILM_SOURCE_POLICY']
                    allowed=('single-all-requests','single-playback-one-byte-probe')
                    if policy not in allowed:raise ValueError('unexpected fixture policy')
                    user_agent=self.headers.get('User-Agent','')
                    family=next((name for name in ('ExoPlayer','stagefright','Dart','SevenMotionReceiver','Lavf','VLC','Mozilla') if name.lower() in user_agent.lower()),'other')
                    owner.emit('mp4-request',method=self.command,range_header=rng if re.fullmatch(r'bytes=\d+-\d*',rng) else ('none' if not rng else 'other'),agent=family,open_transfers=len(owner.active),policy=policy)
                    if os.environ.get('SEVEN_CINEMA_SCENARIO')=='refuse' and getattr(owner,'refuse_classification',False) and rng=='bytes=0-0':
                        owner.emit('forced-classification-failure',status=503,range_header=rng,open_transfers=len(owner.active))
                        return self.reply(b'fixture unavailable',kind,503)
                    if rng=='bytes=0-0' and policy=='single-playback-one-byte-probe':
                        with src.open('rb') as f: sample=f.read(1)
                        return self.reply(sample,kind,206,[('Content-Range',f'bytes 0-0/{size}'),('Accept-Ranges','bytes')])
                if bounded and ext!='mp4':
                    cap=min(1_000_000,int(bounded[1])+1)
                    if ext=="mp4":
                        with src.open("rb") as f: sample=f.read(cap)
                    else:
                        with (owner.root/(channel+".ts")).open("rb") as f: sample=f.read(cap)
                    owner.emit("range-probe",actor=actor,letter=channel)
                    return self.reply(sample,kind,206,[("Content-Range",f"bytes 0-{len(sample)-1}/*")])
                with owner.lock:
                    if owner.active:
                        owner.emit("slot-refused",actor=actor,letter=channel)
                        return self.reply(b"one active stream",kind,429)
                    owner.next_id+=1
                    ident=owner.next_id; owner.active.add(ident)
                    owner.emit("slot-open",actor=actor,letter=channel,id=ident,format=ext)
                proc=None
                try:
                    self.send_response(206 if ext=='mp4' and rng else 200);self.send_header("Content-Type",kind)
                    if ext=='mp4':
                        self.send_header("Accept-Ranges","bytes");self.send_header("Content-Length",str(hi-lo+1))
                        if rng:self.send_header("Content-Range",f"bytes {lo}-{hi}/{size}")
                    self.end_headers()
                    if ext=='mp4':
                        with src.open("rb") as f:
                            f.seek(lo);remaining=hi-lo+1
                            while remaining and (data:=f.read(min(remaining,16384))):
                                self.wfile.write(data);remaining-=len(data);time.sleep(.015)
                    else:
                        proc=subprocess.Popen(["ffmpeg","-nostdin","-v","error","-re","-stream_loop","-1","-i",str(src),
                                               "-c","copy","-mpegts_flags","+resend_headers","-muxrate","1200000","-f","mpegts","pipe:1"],
                                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                        while data:=proc.stdout.read(188*14): self.wfile.write(data)
                except (ConnectionResetError,BrokenPipeError): pass
                finally:
                    # Count the HTTP stream only while its consumer can receive bytes.
                    # Reaping the producer process is host cleanup after disconnection.
                    with owner.lock: owner.active.remove(ident); owner.emit("slot-close",actor=actor,letter=channel,id=ident)
                    if proc:
                        proc.stdout.close()
                        proc.terminate()
                        try: proc.wait(timeout=1)
                        except subprocess.TimeoutExpired: proc.kill(); proc.wait()

            do_HEAD=do_GET

            def do_POST(self):
                if self.path!="/av": return self.send_error(404)
                action=self.headers.get("SOAPAction","").split("#")[-1].strip('"')
                data=self.rfile.read(min(int(self.headers.get("Content-Length",0)),65536))
                fields=""
                if action=="SetAVTransportURI":
                    uri=next((n.text or "" for n in ET.fromstring(data).iter() if n.tag.split('}')[-1]=="CurrentURI"),"")
                    local=owner.test_uri(uri)
                    if not local:
                        owner.emit("unsupported-fixture-uri"); return self.send_error(500)
                    owner.uri=local
                elif action=="Stop": owner.stop()
                elif action=="Play":
                    if not owner.play(): return self.send_error(500)
                elif action=="GetTransportInfo":
                    fields=f"<CurrentTransportState>{owner.state}</CurrentTransportState><CurrentTransportStatus>OK</CurrentTransportStatus><CurrentSpeed>1</CurrentSpeed>"
                elif action=="GetPositionInfo":
                    fields=f"<Track>1</Track><TrackDuration>00:00:16</TrackDuration><TrackURI>{html.escape(owner.uri)}</TrackURI><RelTime>00:00:02</RelTime><AbsTime>00:00:02</AbsTime>"
                owner.emit("soap",action=action)
                env=f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><u:{action}Response xmlns:u="{SERVICE}">{fields}</u:{action}Response></s:Body></s:Envelope>'
                self.reply(env.encode())
        for c in "AB":
            subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(self.root/(c+'.mp4')),
                            "-c","copy","-f","mpegts",str(self.root/(c+'.ts'))],check=True)
        self.server=http.server.ThreadingHTTPServer(("127.0.0.1",PORT),Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        return self

    def __exit__(self,*_):
        self.stop()
        if self.server: self.server.shutdown(); self.server.server_close()
