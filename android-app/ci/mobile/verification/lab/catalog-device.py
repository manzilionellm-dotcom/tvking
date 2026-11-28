"""Measure the normal M3U/Xtream sheet, SQLite commit and selectable rows on the same AVD."""
import concurrent.futures,hashlib,http.server,json,math,re,statistics,subprocess,sys,threading,time
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from labui import PACKAGE,adb,isolate_app,launch,locate,press,tap,tree
from screen_audit import snapshot
clock=time.monotonic
port=18773
host=f'http://127.0.0.1:{port}'
apk,out=map(Path,sys.argv[1:3])
file=out/'catalog-ui.jsonl'
def emit(action,**row):
    with file.open('a') as f:f.write(json.dumps(dict(task=action,**row))+'\n')
def duration(a,b):return None if a is None or b is None else round((b-a)*1000)

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*_): pass
    def do_GET(self):
        start=clock()
        path=urlsplit(self.path)
        action=(parse_qs(path.query).get('action') or ['auth'])[0]
        if path.path=='/list.m3u':
            kind='m3u'; mime='application/vnd.apple.mpegurl'
            data=self.server.playlist
        elif path.path=='/player_api.php':
            kind=action; mime='application/json'
            if action=='get_live_streams':data=self.server.streams
            elif action=='get_live_categories':data=b'[{"category_id":"1","category_name":"LABGROUP000"}]'
            elif action=='auth':data=b'{"user_info":{"auth":1,"status":"Active","max_connections":"1"},"server_info":{}}'
            else:data=b'[]'
        else:
            self.send_error(404);return
        self.send_response(200); self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.end_headers()
        try:self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):return
        self.server.events.append((kind,start,clock(),len(data)))

def entries(server,n):
    server.events=[]
    server.playlist=('#EXTM3U\n'+''.join(f'#EXTINF:-1 tvg-id="lab{i}" group-title="LABGROUP000",LAB{i:05}A\n{host}/media/{i}.ts\n' for i in range(n))).encode()
    server.streams=json.dumps([dict(stream_id=i+1,name=f'LAB{i:05}A',category_id='1',num=i+1,stream_type='live',stream_icon='',epg_channel_id=f'lab{i}') for i in range(n)],separators=(',',':')).encode()
def change_field(node,value):
    tap(node);adb('shell','input','text',value);adb('shell','input','keyevent','KEYCODE_BACK')
def scroll():
    adb('shell','input','swipe','550','1500','550','560','220')
def find_group():
    for move in range(7):
        try:return locate(r'LABGROUP000',1.1)
        except TimeoutError:scroll()
    return locate('LABGROUP000',4)

def sample(mode,n,k,server):
    entries(server,n);adb('shell','pm','clear',PACKAGE);isolate_app()
    adb('shell','pm','set-permission-flags',PACKAGE,'android.permission.POST_NOTIFICATIONS','user-set','user-fixed')
    launch();press(r'Add an M3U list|Ajouter une liste M3U',35)
    if mode=='xtream':press('^Xtream$',6)
    for i,value in enumerate(([host+'/list.m3u'] if mode=='m3u' else [host,'fixture','fixture'])):
        fields=[node for node in tree().iter('node') if node.get('class')=='android.widget.EditText' and node.get('package')==PACKAGE]
        if i>=len(fields):raise RuntimeError("source field inaccessible")
        change_field(fields[i],value)
    button=locate(r"Load my channels|Charger mes cha",8)
    start=clock();tap(button)
    done=threading.Event();obs={}
    def observe():
        while not done.is_set():
            try:
                val=adb('shell','/data/local/tmp/seven-catalog-read',f'/data/user/0/{PACKAGE}/app_flutter/tv_king.db')
                a,b=map(int,val.split(','))
                if a==n and b==n:
                    obs['commit']=clock();break
            except (ValueError,subprocess.SubprocessError):pass
            done.wait(.18)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        watcher=pool.submit(observe)
        try:
            deadline=start+100
            while clock()<deadline and not any(r[0] in ('m3u','get_live_streams') for r in server.events):time.sleep(.07)
            if clock()>=deadline:raise TimeoutError("controlled provider received no catalogue request")
            while clock()<deadline:
                try:group=find_group();break
                except TimeoutError:pass
            else:raise TimeoutError("imported category invisible")
            tap(group);locate(r'LAB00000A',12);select=clock()
            try:watcher.result(timeout=8)
            except concurrent.futures.TimeoutError:pass
        finally:done.set()
    adb('shell','am','force-stop',PACKAGE)
    restart=clock();launch();group=find_group();tap(group);locate('LAB00000A',12);reopened=clock()
    primary=next(e for e in server.events if e[0] in ('m3u','get_live_streams'))
    emit('import',mode=mode,count=n,repeat=k,outcome='ok',source_start_ms=duration(start,primary[1]),
        provider_response_ms=duration(primary[1],primary[2]),provider_bytes=primary[3],
        full_count_visible_in_sqlite_ms=duration(start,obs.get('commit')),first_selectable_ms=duration(start,select),restart_selectable_ms=duration(restart,reopened))
installed=adb("shell","pm","path",PACKAGE).splitlines()[0].removeprefix("package:")
with apk.open('rb') as fileobj:digest=hashlib.file_digest(fileobj,'sha256').hexdigest()
assert adb('shell','sha256sum',installed).split()[0]==digest
emit('installed',sha256=digest,package=PACKAGE)
adb('reverse',f'tcp:{port}',f'tcp:{port}')
with http.server.ThreadingHTTPServer(('127.0.0.1',port),Handler) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        for k in range(2):
            for n in ([5000,20000] if k==0 else [20000,5000]):
                for mode in (['m3u','xtream'] if k==0 else ['xtream','m3u']):
                    try:sample(mode,n,k,server)
                    except Exception as e:
                        emit('import',mode=mode,count=n,repeat=k,outcome='failed',reason=str(e) if type(e) in (TimeoutError,RuntimeError) else type(e).__name__,ui=snapshot())
    finally:server.shutdown()
