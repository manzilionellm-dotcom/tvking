"""A/B live HLS, distinguishable tone and a frame number recoverable from the display."""
import http.server
import io
import datetime
import json
import os
import shutil
import hashlib
import itertools
from zap_identity import hls_index,variant,segments
import re
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PIL import Image

PORT = 18749
BASE = f"http://127.0.0.1:{PORT}"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def make_clip(root, letter):
    out=root/f"{letter}.mp4"
    import tarfile
    import tempfile
    location=Path(__file__).resolve().parent
    with tarfile.open(location/'controlled-sd.tar.xz',mode='r:xz') as tar:
        manifest=json.loads((location/'source.json').read_text())
        if len(manifest)!=32:raise RuntimeError('unexpected number of controlled segments')
        folder=root/('original-'+letter);folder.mkdir(exist_ok=True)
        for i in range(16):
            name=letter+'/'+f'{i:03}.ts'
            info=tar.getmember(name)
            if not info.isfile() or info.size>500000:raise RuntimeError('bad controlled segment')
            data=tar.extractfile(info).read()
            if hashlib.sha256(data).hexdigest()!=manifest[name]:raise RuntimeError('controlled segment digest mismatch')
            (folder/f'{i:03}.ts').write_bytes(data)
        seed=root/(letter+'.ts')
        seed.write_bytes(b''.join(f.read_bytes() for f in sorted(folder.glob('*.ts'))))
    video=['-c','copy']
    if os.environ.get('SEVEN_SOURCE_RESOLUTION')=='1080p':
        video=['-vf','scale=1920:1080:flags=neighbor','-c:v','libx264','-preset','veryfast',
               '-threads','2','-pix_fmt','yuv420p','-crf','18','-g','16','-keyint_min','16',
               '-sc_threshold','0','-bf','0','-c:a','copy']
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-i',str(seed),'-map','0:v','-map','0:a',
                    *video,'-movflags','+faststart',str(out)],check=True)
    return out

def fixture_reference(root):
    reference={}
    for channel in "AB":
        p=root/f"{channel}.mp4"
        with p.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
        result=subprocess.check_output(['ffprobe','-v','error','-show_entries',
            'stream=codec_type,codec_name,width,height,avg_frame_rate,sample_rate,channels','-of','json',str(p)],timeout=8)
        reference[channel]={'sha256':digest,'streams':json.loads(result)['streams']}
    return reference

def witness(png):
    """Return the decoded channel/frame pair, only if both fiducials and colours agree."""
    screen = (png if isinstance(png,Image.Image) else Image.open(io.BytesIO(png))).convert("RGB")
    screen.thumbnail((680, 680))
    w, h = screen.size
    pix = screen.load()
    for y in range(h // 12, 11 * h // 12, 2):
        greens = [x for x in range(w // 10, 9*w//10) if (lambda rgb: rgb[1] > 155 and max(rgb[0], rgb[2]) < 100)(pix[x, y])]
        if not greens:
            continue
        left = greens[len(greens)//2]
        ys = [x for x in range(left + 9, 9*w//10) if (lambda rgb: min(rgb[:2]) > 155 and rgb[2] < 100)(pix[x, y])]
        if not ys:
            continue
        right = ys[len(ys)//2]
        span = right-left
        if span < 16:
            continue
        x = max(0, left - max(4, int(span*.10)))
        r, g, b = pix[x,y]
        channel = "A" if r > 145 and r > 2*max(b,g) else ("B" if b > 145 and b > 2*max(r,g) else None)
        if channel is None:
            continue
        samples = [pix[min(w-1,round(left + span*(8+8*i)/68)), y] for i in range(8)]
        if any(max(rgb)-min(rgb)>55 or 75<max(rgb)<180 for rgb in samples):
            continue
        return channel, sum((int(min(rgb)>145)<<i) for i,rgb in enumerate(samples))
    return None


class Fixture:
    def __init__(self, root):
        self.root = Path(root)
        self.events = []
        self.tag_playback = False
        self.legacy_mode="discontinuous"
        self.clock_origin=time.monotonic()-50
        self.opens = itertools.count(1)
        self.deny_until = 0.0
        self.procs = []
        self.server = None

    def __enter__(self):
        try:
            for channel in "AB":
                clip = make_clip(self.root, channel)
                target = self.root / channel
                target.mkdir()
                self.procs.append(subprocess.Popen([
                    "ffmpeg", "-nostdin", "-v", "error", "-re", "-stream_loop", "-1", "-i", str(clip),
                    "-c", "copy", "-f", "hls", "-hls_time", "1", "-hls_list_size", "8",
                    "-hls_flags", "delete_segments+temp_file", "-hls_delete_threshold", "12",
                    "-hls_segment_filename", str(target/"%09d.ts"), str(target/"live.m3u8")],
                    stderr=subprocess.DEVNULL))
            owner = self
            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_HEAD(self):
                    self.serve(False)

                def do_GET(self):
                    self.serve(True)

                def serve(self, send_body):
                    started=time.monotonic()
                    parsed=urlsplit(self.path);path=parsed.path
                    query=parse_qs(parsed.query);entry=hls_index(query)
                    ticket_value=query.get('ticket',[''])[0]
                    ticket=int(ticket_value) if ticket_value.isdecimal() else None
                    resource=None;sequence=None
                    cat = re.fullmatch(r"/catalog/(2|8|5000|6000|20000)\.m3u",path)
                    media = re.fullmatch(r"/([AB])/(live\.m3u8|[0-9]{9}\.ts)",path)
                    if cat:
                        count = int(cat[1])
                        entries = [f'#EXTM3U url-tvg="{BASE}/guide.xml"'] if count==6000 else ["#EXTM3U"]
                        for index in range(count):
                            channel = "AB"[index%2]
                            if count==6000 and index>=5000:
                                group=f"Movies LAB{(index-5000)//30:03}"
                                title=f"Lab Film {index-5000:04}"
                                address=f"{BASE}/movie/{channel}.mp4?entry={index}"
                            else:
                                group=f"LABGROUP{index//(35 if count==6000 else 100):03}"
                                title=f"LAB{index:05}{channel}"
                                address=f"{BASE}/{channel}/live.m3u8?entry={index}"
                            logo=f' tvg-logo="{BASE}/logo/{index}.png"' if count==6000 else ''
                            entries += [f'#EXTINF:-1 tvg-id="LAB{index:05}"{logo} group-title="{group}",{title}', address]
                        data = ("\n".join(entries)+"\n").encode()
                        status, kind, name = 200, "application/vnd.apple.mpegurl", f"catalog-{count}"
                    elif path=="/guide.xml":
                        today=datetime.datetime.now(datetime.timezone.utc).replace(minute=0,second=0,microsecond=0)
                        stamp=lambda t:t.strftime("%Y%m%d%H%M%S +0000")
                        data=('<tv>'+''.join(f'<channel id="LAB{i:05}"><display-name>LAB{i:05}</display-name></channel><programme start="{stamp(today)}" stop="{stamp(today+datetime.timedelta(hours=2))}" channel="LAB{i:05}"><title>LAB guide</title></programme>' for i in range(5000))+'</tv>').encode()
                        status,kind,name=200,"application/xml","guide"
                    elif (logo:=re.fullmatch(r'/logo/(\d+)\.png',path)):
                        n=int(logo[1]); temp=io.BytesIO()
                        Image.new('RGB',(200,280),((23*n)%256,(51*n)%256,(17*n)%256)).save(temp,format='PNG')
                        data=temp.getvalue();status,kind,name=200,"image/png","logo"
                    elif (movie:=re.fullmatch(r'/movie/([AB])\.mp4',path)):
                        data=(owner.root/(movie[1]+".mp4")).read_bytes()
                        status,kind,name=200,"video/mp4","movie-"+movie[1]
                    elif media:
                        name = media[1]
                        kind = "video/mp2t" if path.endswith(".ts") else "application/vnd.apple.mpegurl"
                        try:
                            data = (owner.root/path[1:]).read_bytes()
                            status = 200
                        except FileNotFoundError:
                            data, status = b"", 404
                        if owner.legacy_mode=='discontinuous':
                            if media[2]=='live.m3u8':
                                seq=int(time.monotonic()-owner.clock_origin)-8
                                header=f'#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n#EXT-X-MEDIA-SEQUENCE:{seq}\n#EXT-X-DISCONTINUITY-SEQUENCE:{max(0,(seq-1)//16)}\n'
                                data=(header+''.join(('#EXT-X-DISCONTINUITY\n' if n%16==0 else '')+f'#EXTINF:1.000,\n{n:09}.ts\n'for n in range(seq,seq+8))).encode()
                            else:data=(owner.root/('original-'+name)/f"{int(media[2][:-3])%16:03}.ts").read_bytes()
                            status=200
                        resource='variant' if media[2]=='live.m3u8' else 'segment'
                        if owner.tag_playback and status==200 and entry in (0,1):
                            if media[2]=='live.m3u8' and ticket is None:
                                ticket=next(owner.opens);resource='master';data=variant(media[1],entry,ticket)
                            elif media[2]=='live.m3u8':
                                data=segments(data,entry,ticket)
                            else:sequence=int(media[2].split('.')[0])
                        if time.monotonic() < owner.deny_until:
                            data, status = b"", 503
                    else:
                        self.send_error(404); return
                    self.send_response(status); self.send_header("Content-Type", kind)
                    self.send_header("Content-Length", len(data)); self.end_headers()
                    headers_sent=time.monotonic()
                    body_complete = True
                    try:
                        if send_body: self.wfile.write(data)
                    except (BrokenPipeError, ConnectionResetError):
                        body_complete = False
                    # Catalogue fixture identifiers only. Never retain raw query strings.
                    event_meta={'method':'GET' if send_body else 'HEAD','body_completed':body_complete}
                    if entry is not None:event_meta['lab_entry']=entry
                    if resource:event_meta.update(resource=resource,session=ticket,sequence=sequence)
                    if name=="logo":
                        event_meta["lab_logo_index"]=int(path.rsplit("/",1)[-1].split(".")[0])
                    owner.events.append({**event_meta,"t":started,"headers_sent":headers_sent,"end":time.monotonic(),"source":name,"status":status,
                                         "kind":"playlist" if kind.endswith("mpegurl") else "segment",
                                         "independent":self.headers.get("User-Agent","").startswith("Independent7Motion")})
            self.server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT),Handler)
            threading.Thread(target=self.server.serve_forever,daemon=True).start()
            for _ in range(100):
                if all((self.root/c/"live.m3u8").exists() for c in "AB"):
                    return self
                time.sleep(.1)
            raise RuntimeError("live HLS fixture did not start")
        except BaseException:
            self.__exit__(None,None,None); raise

    def __exit__(self, *_):
        if self.server: self.server.shutdown(); self.server.server_close()
        for proc in self.procs: proc.terminate()
        for proc in self.procs:
            try: proc.wait(timeout=5)
            except subprocess.TimeoutExpired: proc.kill(); proc.wait()
