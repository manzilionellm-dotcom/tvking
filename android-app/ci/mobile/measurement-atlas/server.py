import http.server,json,subprocess,sys,time
from pathlib import Path
from urllib.parse import urlsplit
n=int(sys.argv[1]);out=Path(sys.argv[2]);dbpath=sys.argv[3]
base='http://127.0.0.1:18880';events=[];ready=False
payload=('#EXTM3U\n'+''.join(f'#EXTINF:-1 tvg-id="lab{i}",SEVEN-42-{i}\n{base}/fixture/{i}.ts\n' for i in range(n))).encode()
own=b'#EXTM3U\n#EXTINF:-1 tvg-id="own",SEVEN-OWN\nhttp://127.0.0.1:18880/fixture/own.ts\n'
def rows():
    raw=subprocess.check_output(['adb','shell','/data/local/tmp/read-panel',dbpath,str(n)],timeout=25,text=True).strip()
    return [int(v) for v in raw.split(',')]
def event(**e):
    events.append(dict(monotonic=time.monotonic(),**e));out.write_text(json.dumps(events,indent=2))
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):self.go()
    def do_GET(self):self.go()
    def go(self):
        global ready
        p=urlsplit(self.path).path;status=200;ct='application/json'
        body=self.rfile.read(int(self.headers.get('Content-Length','0')))
        result={}
        if p=='/test/profile':result={'count':n}
        elif p=='/test/allow':
            before=rows();ready=True;event(step='allow-revision',personal=before)
        elif p=='/test/complete':
            result=json.loads(body);event(step='confirmed',android=result)
        elif p=='/test/own.m3u':event(step='personal-list',status=200);result=own
        elif p=='/test/assigned.m3u':event(step='assigned-list-revision-42',size=n);result=payload
        elif p.startswith('/api/device-proof'):result={'ok':True}
        elif p.startswith('/api/heartbeat'):result={'exists':True,'paid':True,'status':'active'}
        elif p.startswith('/api/device-source/'):
            status=200 if ready else 503
            result={'rev':42,'sources':[{'type':'m3u','m3u_url':base+'/test/assigned.m3u','label':'Atlas LAB'}]} if ready else {}
            event(step='get-revision',status=status,revision=42 if ready else None)
        elif p.startswith('/api/box/ack/'):
            a=json.loads(body)['orders'][0];state=a['state']
            closed=rows() if state=='applied' else None
            event(step='ack-'+state,revision=a.get('config_rev'),order_correct=a['order_id']=='ord_00000042',disk_counts=closed)
            result={'results':[{'order_id':'ord_00000042','state':state,'status':200}]}
        else:status=404;event(step='unhandled-fixture-endpoint',status=status)
        answer=result if isinstance(result,bytes) else json.dumps(result).encode()
        self.send_response(status);self.send_header('Content-Type','application/vnd.apple.mpegurl' if isinstance(result,bytes) else ct);self.send_header('Content-Length',str(len(answer)));self.end_headers()
        self.wfile.write(answer)
http.server.ThreadingHTTPServer(('127.0.0.1',18880),Handler).serve_forever()
