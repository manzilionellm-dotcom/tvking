"""Measure the normal M3U/Xtream sheet, SQLite commit and selectable rows on the same AVD."""
import os,concurrent.futures,hashlib,http.server,json,math,re,statistics,subprocess,sys,threading,time
from installed_apk import installed_digest
from pathlib import Path
from normal_input import open_form,enter_actual,wait_result,find,recover_system_ui,hide_ime
from urllib.parse import urlsplit,parse_qs
from labui import open_fixture_group,choose,set_field,fields, enter, postpone_optimizer, PACKAGE,adb,isolate_app,launch,locate,press,tap,tree
from screen_audit import snapshot
from catalog_view import bounds, dock_top
clock=time.monotonic
port=18773
host=f'http://127.0.0.1:{port}'
apk,out=map(Path,sys.argv[1:3])
file=out/'catalog-ui.jsonl'
os.environ['SEVEN_SYSTEM_DIALOG_LOG']=str(out/'system-dialogs.jsonl')
def emit(action,**row):
    with file.open('a') as f:f.write(json.dumps(dict(task=action,**row))+'\n')
def duration(a,b):return None if a is None or b is None else round((b-a)*1000)

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*_): pass
    def do_GET(self):
        start=clock()
        path=urlsplit(self.path)
        query=parse_qs(path.query)
        action=(query.get('action') or ['auth'])[0]
        # Snapshot the attempt at receipt, even if the write completes after the timeout.
        trial=self.server.trial
        if path.path=='/list.m3u':
            kind='m3u'; mime='application/vnd.apple.mpegurl'
            if query.get('trial')!=[trial['id']]:
                self.send_error(404);return
            data=self.server.playlist
        elif path.path=='/player_api.php':
            kind=action; mime='application/json'
            if query.get('username')!=[trial['user']] or query.get('password')!=[trial['password']]:
                trial['denied']+=1
                self.send_error(401);return
            if action=='get_live_streams':data=self.server.streams
            elif action=='get_live_categories':data=b'[{"category_id":"1","category_name":"LABGROUP000"}]'
            elif action=='auth':data=b'{"user_info":{"auth":1,"status":"Active","max_connections":"1"},"server_info":{}}'
            else:data=b'[]'
        else:
            self.send_error(404);return
        event=[kind,start,None,len(data)]
        trial['calls'].append(event)
        self.send_response(200); self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.end_headers()
        try:self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):return
        event[2]=clock()

def entries(server,n):
    server.playlist=('#EXTM3U\n'+''.join(f'#EXTINF:-1 tvg-id="lab{i}" group-title="LABGROUP000",LAB{i:05}A\n{host}/media/{i}.ts\n' for i in range(n))).encode()
    server.streams=json.dumps([dict(stream_id=i+1,name=f'LAB{i:05}A',category_id='1',num=i+1,stream_type='live',stream_icon='',epg_channel_id=f'lab{i}') for i in range(n)],separators=(',',':')).encode()
def scroll():
    # Only drag the exposed app window. The old absolute 550,1500 is invalid after rotation.
    root=tree()
    app=[bounds(n) for n in root.iter('node') if n.get('package')==PACKAGE]
    if not app:return
    l=min(x[0] for x in app);t=min(x[1] for x in app)
    r=max(x[2] for x in app);b=max(x[3] for x in app)
    cut=dock_top(root,PACKAGE)
    if cut is not None:b=min(b,cut-12)
    if r-l>40 and b-t>110:
        adb('shell','input','swipe',str((l+r)//2),str(t+(b-t)*73//100),str((l+r)//2),str(t+(b-t)*35//100),'300')

def device_transfer(trial):
    observed_path=os.environ.get('SEVEN_CATALOG_METRICS')
    if not observed_path:return None
    data=Path(observed_path)
    if not data.is_file():return None
    with data.open() as f:
        f.seek(trial.get('metrics_offset',0))
        for line in f:
            try:value=json.loads(line)
            except ValueError:continue
            if value.get('trial')==trial['id']:return value
    return None

def observed(trial):
    calls=trial['calls'];start=trial.get('start')
    primary=next((ev for ev in calls if ev[0] in ('m3u','get_live_streams')),None)
    return dict(stage=trial['stage'],android_download=device_transfer(trial),input_fields_confirmed=trial.get('verified_fields'),source_start_ms=duration(start,primary[1]) if primary else None,
        provider_response_ms=duration(primary[1],primary[2]) if primary else None,
        provider_bytes=primary[3] if primary and primary[2] is not None else None,
        xtream_auth_accepted=any(ev[0]=='auth' for ev in calls) if trial['mode']=='xtream' else None,
        fixture_auth_denied=trial['denied'],full_count_visible_in_sqlite_ms=duration(start,trial.get('commit')),
        first_selectable_ms=duration(start,trial.get('select')),restart_selectable_ms=duration(trial.get('restart'),trial.get('reopen')))

def first_selectable():
    deadline = clock() + 110
    while True:
        postpone_optimizer()
        try:
            return open_fixture_group('LABGROUP000', r'LAB00000A')
        except TimeoutError:
            if clock() >= deadline:
                raise
            time.sleep(.3)


def sample(mode,n,k,server):
    trial_id=f'{mode}{n}r{k}'
    trial=server.trial=dict(stage='clean-install-state',mode=mode,id=trial_id,user='user'+trial_id,password='pass'+trial_id,calls=[],denied=0)
    metrics=os.environ.get('SEVEN_CATALOG_METRICS')
    if metrics and Path(metrics).is_file():trial['metrics_offset']=Path(metrics).stat().st_size
    entries(server,n)
    trial['stage']='reset-test-state'
    adb('shell','pm','clear',PACKAGE)
    trial['stage']='isolate-fixture-traffic'
    isolate_app()
    if int(adb('shell','getprop','ro.build.version.sdk'))>=33:
        adb('shell','pm','grant',PACKAGE,'android.permission.POST_NOTIFICATIONS')
    os.environ['SEVEN_CATALOG_STAGE']=trial['stage']='open-form'
    recover_system_ui()
    launch()
    postpone_optimizer()
    open_form(mode)
    os.environ['SEVEN_CATALOG_STAGE']=trial['stage']='fill-form'
    values=[host+'/list.m3u?trial='+trial_id] if mode=='m3u' else [host,trial['user'],trial['password']]
    trial['verified_fields']=enter_actual(mode,values)
    button=wait_result(lambda root:find(root,r"Load my channels|Charger mes cha"),15)
    start=trial['start']=clock();os.environ['SEVEN_CATALOG_STAGE']=trial['stage']='submit-form';tap(button)
    done=threading.Event()
    def observe():
        while not done.is_set():
            try:
                val=adb('shell','/data/local/tmp/seven-catalog-read',f'/data/user/0/{PACKAGE}/app_flutter/tv_king.db')
                a,b=map(int,val.split(','))
                if a==n and b==n:
                    trial['commit']=clock();break
            except (ValueError,subprocess.SubprocessError):pass
            done.wait(.18)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        watcher=pool.submit(observe)
        try:
            os.environ['SEVEN_CATALOG_STAGE']=trial['stage']='provider-request'
            deadline=start+200
            while clock()<deadline and not any(r[0] in ('m3u','get_live_streams') for r in trial['calls']):time.sleep(.07)
            if clock()>=deadline:raise TimeoutError("controlled provider received no catalogue request")
            os.environ['SEVEN_CATALOG_STAGE']=trial['stage']='first-selectable'
            first_selectable();trial['select']=clock()
            try:watcher.result(timeout=8)
            except concurrent.futures.TimeoutError:pass
        finally:done.set()
    adb('shell','am','force-stop',PACKAGE)
    os.environ['SEVEN_CATALOG_STAGE']=trial['stage']='restart-selectable';trial['restart']=clock()
    launch();first_selectable();trial['reopen']=clock()
    os.environ['SEVEN_CATALOG_STAGE']=trial['stage']='complete'
    results=observed(trial)
    complete=(results['provider_bytes'] is not None and results['full_count_visible_in_sqlite_ms'] is not None
              and results['first_selectable_ms'] is not None and results['restart_selectable_ms'] is not None)
    emit('import',mode=mode,count=n,repeat=k,outcome='ok' if complete else 'incomplete',**results)

with apk.open('rb') as fileobj:digest=hashlib.file_digest(fileobj,'sha256').hexdigest()
assert installed_digest(PACKAGE)==digest
emit('installed',sha256=digest,package=PACKAGE)
adb('reverse',f'tcp:{port+1 if os.environ.get("SEVEN_CATALOG_METRICS") else port}',f'tcp:{port}')
with http.server.ThreadingHTTPServer(('127.0.0.1',port),Handler) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        for k in range(int(os.environ.get("SEVEN_CATALOG_REPEATS","2"))):
            for n in ([5000,20000] if k==0 else [20000,5000]):
                for mode in (['m3u','xtream'] if k==0 else ['xtream','m3u']):
                    if os.environ.get('CATALOG_TEST') not in (None,'',mode,f'{mode}-{n}'):continue
                    try:sample(mode,n,k,server)
                    except Exception as e:
                        try:
                            with (out/(str(mode)+'-'+str(n)+'-'+str(k)+'-dernier-ecran.png')).open('wb') as shot:
                                subprocess.run(['adb','exec-out','screencap','-p'],stdout=shot,timeout=10)
                        except (OSError,subprocess.SubprocessError):pass
                        emit('import',mode=mode,count=n,repeat=k,outcome='failed',reason=str(e) if type(e) in (TimeoutError,RuntimeError) else type(e).__name__,ui=snapshot(),**observed(server.trial))
    finally:server.shutdown()
