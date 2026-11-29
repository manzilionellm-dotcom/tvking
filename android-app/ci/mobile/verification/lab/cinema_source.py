"""Xtream, XMLTV and byte-range MP4 fixtures for the signed 7 MOTION app."""
import base64
import datetime as dt
import http.server
import json
import re
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote

from media_fixture import make_clip

PORT = 18753
BASE = f"http://127.0.0.1:{PORT}"
UTC = dt.timezone.utc


def prepare(root):
    srt = root/"sub.srt"
    srt.write_text("1\n00:00:00,000 --> 00:01:01,000\nLAB SUB ONE\n\n2\n00:01:01,100 --> 00:02:04,000\nLAB SUB TWO\n")
    for letter in "AB":
        seed = make_clip(root,letter)
        movie = root/f"feature-{letter}.mp4"
        # 248 distinct optical counters; the decoded marker divided by two is media time in seconds.
        subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-i",str(seed),
                        "-f","lavfi","-i","sine=f=440:sample_rate=48000",
                        "-f","lavfi","-i","sine=f=880:sample_rate=48000","-i",str(srt),
                        "-map","0:v:0","-map","1:a:0","-map","2:a:0","-map","3:s:0",
                        "-vf","setpts=8*PTS,fps=2","-t","124","-c:v","libx264","-threads","2",
                        "-preset","ultrafast","-pix_fmt","yuv420p","-g","4","-keyint_min","4","-sc_threshold","0",
                        "-c:a","aac","-c:s","mov_text","-metadata:s:a:0","language=eng",
                        "-metadata:s:a:1","language=fra","-metadata:s:s:0","language=eng",
                        "-movflags","+faststart",str(movie)],check=True)
        subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-i",str(movie),"-map","0:v:0","-map","0:a:0",
                        "-c","copy","-f","mpegts",str(root/f"feature-{letter}.ts")],check=True)


def program_times():
    epoch=int(time.time())//60*60
    return [(epoch-1200,epoch-600,"LABREPLAY"),(epoch-600,epoch+600,"LABNOW"),(epoch+600,epoch+1200,"LABNEXT")]


def xtream(action, programs=None):
    cats=[dict(category_id="1",category_name="LABGROUP",parent_id=0)]
    if not action:
        return {"user_info":{"auth":1,"status":"Active","username":"lab","password":"lab",
                             "max_connections":"1","allowed_output_formats":["ts"]},
                "server_info":{"url":"127.0.0.1","port":str(PORT),"server_protocol":"http","timezone":"UTC",
                               "timestamp_now":int(time.time())}}
    if action in ("get_live_categories","get_series_categories","get_vod_categories"): return cats
    if action=="get_live_streams":
        return [dict(stream_id=1,name="LABLIVE",category_id="1",stream_type="live",
                     epg_channel_id="LABLIVE",tv_archive=1,tv_archive_duration=2)]
    if action=="get_vod_streams":
        return [dict(stream_id=101,name="LABMOVIE",stream_type="movie",category_id="1",container_extension="mp4",stream_icon=BASE+"/cover-movie.png")]
    if action=="get_vod_info": return {"info":{"name":"LABMOVIE","plot":"LAB movie, 124 seconds","duration_secs":124}}
    if action=="get_series": return [dict(series_id=201,name="LABSERIES",category_id="1",cover=BASE+"/cover-series.png")]
    if action=="get_series_info":
        return dict(info=dict(name="LABSERIES"),seasons=[dict(season_number=1)],episodes={"1":[
            dict(id=str(301+i),episode_num=i+1,title=f"LABEP{i+1}",container_extension="mp4",
                 season=1,info=dict(duration_secs=124)) for i in range(2)]})
    if action in ("get_short_epg","get_simple_data_table"):
        return {"epg_listings":[dict(id=str(i),epg_id="LABLIVE",channel_id="LABLIVE",start_timestamp=str(start),
                                     stop_timestamp=str(stop),end_timestamp=str(stop),has_archive=1,
                                     title=base64.b64encode(name.encode()).decode(),description="",
                                     start=dt.datetime.fromtimestamp(start,UTC).strftime("%Y-%m-%d %H:%M:%S"),
                                     end=dt.datetime.fromtimestamp(stop,UTC).strftime("%Y-%m-%d %H:%M:%S"))
                                for i,(start,stop,name) in enumerate(programs if programs is not None else program_times())]}
    return []


def guide(programs=None):
    stamp=lambda ts: dt.datetime.fromtimestamp(ts,UTC).strftime("%Y%m%d%H%M%S +0000")
    entries=''.join(f'<programme channel="LABLIVE" start="{stamp(a)}" stop="{stamp(b)}"><title>{n}</title></programme>'
                    for a,b,n in (programs if programs is not None else program_times()))
    return ('<tv><channel id="LABLIVE"><display-name>LABLIVE</display-name></channel>'+entries+'</tv>').encode()


class CinemaSource:
    def __init__(self,directory):
        self.root=Path(directory); self.events=[]; self.server=None; self.programs=program_times()
    def __enter__(self):
        prepare(self.root); owner=self
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def serve(self):
                url=urlsplit(self.path); path=unquote(url.path); query=parse_qs(url.query)
                if path in ("/cover-movie.png","/cover-series.png"):
                    from poster_probe import cover
                    kind=path[7:-4];data=cover(kind)
                    self.send_response(200);self.send_header("Content-Type","image/png");self.send_header("Content-Length",str(len(data)));self.end_headers()
                    if self.command!="HEAD":self.wfile.write(data)
                    owner.events.append({"t":time.monotonic(),"resource":"poster-"+kind,"status":200});return
                if path in ("/player_api.php","/xmltv.php"):
                    action=query.get("action",[""])[0]
                    if path.endswith("xmltv.php"):
                        data=guide(owner.programs); ctype="application/xml"; what="xmltv"
                    else:
                        data=json.dumps(xtream(action,owner.programs)).encode();ctype="application/json";what=action or "login"
                    self.send_response(200); self.send_header("Content-Type",ctype)
                    self.send_header("Content-Length",str(len(data)));self.end_headers()
                    if self.command!="HEAD": self.wfile.write(data)
                    owner.events.append({"t":time.monotonic(),"resource":what,"status":200});return
                specs=[(r'/movie/lab/lab/101\.mp4',"movie","A","mp4"),
                       (r'/series/lab/lab/301\.mp4',"episode1","A","mp4"),
                       (r'/series/lab/lab/302\.mp4',"episode2","B","mp4"),
                       (r'/(?:live/)?lab/lab/1(?:\.ts)?',"live","A","ts"),
                       (r'/(?:live/)?timeshift/lab/lab/[^/]+/[^/]+/1(?:\.ts)?',"replay","B","ts")]
                spec=next((s for s in specs if re.fullmatch(s[0],path)),None)
                if not spec: self.send_error(404);return
                _,what,ch,ext=spec
                if what=="replay":
                    a,b,_=owner.programs[0]
                    expected=dt.datetime.fromtimestamp(a,UTC).strftime("%Y-%m-%d:%H-%M")
                    minutes=(b-a)//60
                    # Both forms are produced by the real app depending on the original live prefix.
                    if path not in (f"/timeshift/lab/lab/{minutes}/{expected}/1.ts",
                                    f"/live/timeshift/lab/lab/{minutes}/{expected}/1.ts"):
                        try:
                            sent=dt.datetime.strptime(path.split("/")[-2],"%Y-%m-%d:%H-%M").replace(tzinfo=UTC)
                            delta=round((sent.timestamp()-a)/60)
                        except ValueError:
                            delta=None
                        owner.events.append({"t":time.monotonic(),"resource":"incorrect-archive-time","status":404,
                                             "requested_minus_program_min":delta})
                        self.send_error(404);return
                file=owner.root/f"feature-{ch}.{ext}"
                total=file.stat().st_size; start=0;end=total-1;status=200
                header=self.headers.get("Range","")
                if header:
                    match=re.fullmatch(r"bytes=(\d*)-(\d*)",header)
                    if not match or not any(match.groups()): self.send_error(416);return
                    if match[1]: start=int(match[1]);end=min(end,int(match[2])) if match[2] else end
                    else: start=max(0,total-int(match[2]))
                    if start>=total or start>end:
                        self.send_response(416);self.send_header("Content-Range",f"bytes */{total}");self.end_headers();return
                    status=206
                self.send_response(status);self.send_header("Accept-Ranges","bytes")
                self.send_header("Content-Type","video/mp4" if ext=="mp4" else "video/mp2t")
                self.send_header("Content-Length",str(end-start+1))
                if status==206:self.send_header("Content-Range",f"bytes {start}-{end}/{total}")
                self.end_headers()
                owner.events.append({"t":time.monotonic(),"resource":what,"status":status,"start":start,"end":end})
                if self.command=="HEAD":return
                try:
                    with file.open("rb") as stream:
                        stream.seek(start);left=end-start+1
                        while left:
                            b=stream.read(min(left,65536))
                            if not b:break
                            self.wfile.write(b);left-=len(b)
                except (ConnectionResetError,BrokenPipeError):pass
            do_GET=do_HEAD=serve
        self.server=http.server.ThreadingHTTPServer(("127.0.0.1",PORT),Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        return self
    def __exit__(self,*_):
        if self.server:self.server.shutdown();self.server.server_close()
