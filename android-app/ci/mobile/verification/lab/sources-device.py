"""Drive a real installation through two personal lists and a refused refresh."""
import hashlib,http.server,json,os,re,subprocess,sys,threading,time
from pathlib import Path
from urllib.parse import urlsplit
from labui import adb,tap,tree,launch,PACKAGE,isolate_app,postpone_optimizer
from installed_apk import installed_digest
from normal_input import known,open_form,enter_actual,wait_result,find
from catalog_view import bounds
apk,out=map(Path,sys.argv[1:])
port=18876
base=f'http://127.0.0.1:{port}'
file=out/'two-sources.json'
data={'package':PACKAGE,'sha256':installed_digest(PACKAGE),'steps':[],'requests':[]}
with apk.open('rb') as f:assert data['sha256']==hashlib.file_digest(f,'sha256').hexdigest()
def note(k,**vals):
    data['steps'].append({'stage':k,**vals})
    file.write_text(json.dumps(data,indent=2))
phase='original'
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        path=urlsplit(self.path).path
        if re.fullmatch(r'/[AB]\.m3u',path):
            s=path[1];code=503 if s=='B' and phase=='refused' else 200
            vs=['SD','HD'] if phase=='original' else ['HD','SD']
            body=('#EXTM3U\n'+''.join(f'#EXTINF:-1 tvg-id="seven.dup" group-title="SEVENSOURCE{s}",Station Seven\n{base}/media/{s}/{v}.mp4\n' for v in vs)).encode() if code==200 else b'Test source temporarily unavailable'
            data['requests'].append([phase,s+'-list',code]);mime='application/vnd.apple.mpegurl'
        elif re.fullmatch(r'/media/[AB]/(?:SD|HD)\.mp4',path):
            code=200;body=(Path(os.environ['RUNNER_TEMP'])/'seven-sources.mp4').read_bytes();mime='video/mp4';data['requests'].append([phase,'/'.join(path.split('/')[-2:]),code])
        else:self.send_error(404);return
        self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(body)));self.end_headers()
        try:self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):pass
def disk():
    text=adb('shell','/data/local/tmp/seven-source-read',f'/data/user/0/{PACKAGE}/app_flutter/tv_king.db')
    rows=[]
    for item in text.splitlines():
        parts=item.strip().split()
        if len(parts)==4 and parts[1].startswith(base) and parts[2].startswith(base):
            rows.append({'list_id':int(parts[0]),'source':parts[1].rsplit('/',1)[-1].split('.')[0],'variant':parts[2].split('/')[-1].split('.')[0],'favorite':int(parts[3])})
    return rows
def wait_for(test,seconds=48):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            result=test()
            if result:return result
        except (subprocess.SubprocessError,OSError):pass
        time.sleep(.45)
    raise TimeoutError('fixture condition missing')
def exact(pattern):
    return wait_result(lambda r:find(r,pattern),25)
def home():
    adb('shell','am','force-stop',PACKAGE)
    launch()
    postpone_optimizer()
def choose_scrolling(pattern):
    for _ in range(8):
        r=tree();node=find(r,pattern)
        if node is not None:tap(node);return
        app=[bounds(n) for n in r.iter('node') if n.get('package')==PACKAGE]
        if not app:time.sleep(.4);continue
        w=max(q[2] for q in app);h=max(q[3] for q in app)
        adb('shell','input','swipe',str(w//2),str(h*75//100),str(w//2),str(h*38//100),'370')
    raise TimeoutError('fixture menu missing')
def manage():
    home()
    tap(exact(r'^My account$|^Mon compte$'))
    choose_scrolling(r'(?:^|\n)(?:Settings|Paramètres)(?:$|\n)')
    choose_scrolling(r'(?:^|\n)(?:My playlists|Mes (?:listes|playlists))(?:$|\n)')
    exact(r'^Add a playlist$|^Ajouter une (?:liste|playlist)$')
def enter(s):
    if s=='B':
        manage()
        tap(exact(r'^Add a playlist$|^Ajouter une (?:liste|playlist)$'))
    open_form('m3u')
    typed=enter_actual('m3u',[base+'/'+s+'.m3u'])
    tap(exact(r'Load my channels|Charger mes cha'))
    rows=wait_for(lambda: disk() if any(r['source']==s for r in disk()) else None)
    note('imported-'+s,fields=typed,rows=rows)
def pick_b():
    home()
    # An ordinary category tap exposes the two identically named channel rows.
    choose_scrolling(r'^SEVENSOURCEB(?:\s|$)')
    def two(r):
        nodes=[n for n in r.iter('node') if n.get('package')==PACKAGE and re.search(r'(?:^|\n)Station Seven(?:$|\n)',known(n),re.I)]
        unique={bounds(n)[1]:n for n in nodes if bounds(n)[3]>bounds(n)[1]+5}
        return [unique[k] for k in sorted(unique)] if len(unique)==2 else None
    nodes=wait_result(two,35)
    l,t,r,b=bounds(nodes[1]);x=str((l+r)//2);y=str((t+b)//2)
    adb('shell','input','swipe',x,y,x,y,'900')
    expected=lambda:[(q['source'],q['variant']) for q in disk() if q['favorite']]
    wait_for(lambda:expected()==[('B','HD')],18)
    note('favorite-B-HD',rows=disk())
def refresh_b():
    manage()
    def matching(root):
        choices=[n for n in root.iter('node') if n.get('package')==PACKAGE and re.fullmatch(r'Re-sync|Resynchroniser|Re-synchroniser|Resynchronisation',known(n),re.I)]
        # After two ordinary imports, select the re-sync button whose vertical center is closest to the B URL.
        target=find(root,r'/B\.m3u')
        if target is None or not choices:return None
        center=lambda n:(bounds(n)[1]+bounds(n)[3])//2
        return min(choices,key=lambda n:abs(center(n)-center(target)))
    tap(wait_result(matching,35))
    wait_for(lambda:any(phase==v[0] and v[1]=='B-list' for v in data['requests']),40)
    time.sleep(3)
def play_favorite():
    home();root=tree()
    choices=[n for n in root.iter('node') if n.get('package')==PACKAGE and re.fullmatch('Favorites|Favoris',known(n),re.I)]
    if choices:tap(max(choices,key=lambda n:bounds(n)[1]))
    else:tap(exact(r'^Favorites$|^Favoris$'))
    tap(exact(r'Station Seven'))
    wait_for(lambda:any(phase==v[0] and v[1]=='B/HD.mp4' for v in data['requests']),45)
    note('favorite-selected-after-restart',rows=disk(),media_requested='B/HD')
stage='preparation'
adb('reverse',f'tcp:{port}',f'tcp:{port}')
with http.server.ThreadingHTTPServer(('127.0.0.1',port),H) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        isolate_app();home()
        stage='import-A';enter('A')
        stage='import-B';enter('B')
        stage='choose-favorite';pick_b()
        phase='reorder';stage='source-order';refresh_b()
        rows=disk();assert [(q['source'],q['variant']) for q in rows if q['favorite']]==[('B','HD')]
        note('favorite-after-reorder',rows=rows)
        phase='refused';stage='refused-refresh';refresh_b()
        rows=disk();assert [(q['source'],q['variant']) for q in rows if q['favorite']]==[('B','HD')] and len(rows)==4
        note('retained-after-503',rows=rows)
        stage='reopen-favorite';play_favorite()
        note('complete')
    except Exception as e:
        note('unfinished',attempt=stage,error=type(e).__name__)
        raise
    finally:server.shutdown()
