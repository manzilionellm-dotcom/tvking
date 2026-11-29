"""Drive a real installation through two personal lists and a refused refresh."""
import hashlib,http.server,json,os,re,subprocess,sys,threading,time
from pathlib import Path
from urllib.parse import urlsplit
from labui import adb,tap,tree,launch,PACKAGE,isolate_app,postpone_optimizer,accessibility,fields,ime_shown
from screen_audit import snapshot,forensic_state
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
def write_fixture_field(index,value):
    node=fields(2,25)[index]
    if not accessibility(node,'set',value):
        tap(node)
        time.sleep(.5)
        adb('shell','input','text',value)
    def filled(root):
        return next((n for n in root.iter('node') if n.get('package')==PACKAGE
            and n.get('class')=='android.widget.EditText'
            and value in (n.get('text'),n.get('content-desc'))),None)
    wait_result(filled,16)
    if ime_shown():
        adb('shell','input','keyevent','KEYCODE_BACK')
        time.sleep(.5)
    return True

def enter(s):
    home()
    try:
        open_form('m3u')
    except TimeoutError:
        manage()
        button=exact(r'^Add a playlist$|^Ajouter une (?:liste|playlist)$')
        if not accessibility(button,'click'):tap(button)
        open_form('m3u')
    rows=fields(2,25)
    if len(rows)!=2:raise RuntimeError('Nombre inattendu de champs M3U')
    note('form-'+s,editable_fields=len(rows))
    write_fixture_field(0,base+'/'+s+'.m3u')
    write_fixture_field(1,'Seven'+s)
    def submit(r):
        node=find(r,r'^Load my channels$|^Charger mes cha')
        if node is None:return None
        left,top,right,bottom=bounds(node)
        return node if right>left and bottom>top+10 else None
    btn=wait_result(submit,20)
    note('submit-'+s,values_verified=True,button_bounds=bounds(btn),ime_visible=ime_shown())
    if not accessibility(btn,'click'):tap(btn)
    wait_for(lambda:any(r[1]==s+'-list' and r[2]==200 for r in data['requests']),50)
    rows=wait_for(lambda: disk() if {r['variant'] for r in disk() if r['source']==s}=={'SD','HD'} else None)
    note('imported-'+s,rows=rows)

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
        target=find(root,r'/B\.m3u|^SevenB$')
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
    def attempt(stage,action):
        try:
            action()
            return True
        except Exception as error:
            note('incomplete',attempt=stage,error=type(error).__name__,screen=snapshot(),activity=forensic_state())
            capture_masked(stage)
            return False

    def capture_masked(stage):
        # Seuls les pixels de petits libellés publics ou du catalogue d'essai
        # sont conservés. Une MAC, un code ou un autre champ restent masqués.
        import io
        from PIL import Image
        try:
            raw=Image.open(io.BytesIO(subprocess.check_output(['adb','exec-out','screencap','-p'],timeout=18))).convert('RGB')
            masked=Image.new('RGB',raw.size,(36,36,36))
            for node in tree().iter('node'):
                label=known(node)
                if not re.fullmatch(r'Station Seven|SEVENSOURCE[AB]|Seven[AB]|M3U URL|Name .optional.|Load my channels|Cancel|My own source|My playlists|Settings|My account|Re-sync|Add a playlist|Favorites|Home',label,re.I):continue
                box=bounds(node)
                if 4<box[2]-box[0]<raw.width*.7 and 4<box[3]-box[1]<raw.height*.065:
                    masked.paste(raw.crop(box),box[:2])
            masked.save(out/(stage+'-masked.png'))
        except (OSError,subprocess.SubprocessError,ValueError):pass

    def preservation():
        rows=disk()
        if len(rows)!=4 or [(q['source'],q['variant']) for q in rows if q['favorite']]!=[('B','HD')]:
            raise RuntimeError('Correspondance du favori non vérifiée')
        return rows

    try:
        isolate_app()
        imported_a=attempt('import-A',lambda:enter('A'))
        imported_b=attempt('import-B',lambda:enter('B'))
        outcomes=[imported_a,imported_b]
        if imported_b:
            liked=attempt('choose-favorite',pick_b)
            outcomes.append(liked)
            phase='reorder'
            reordered=attempt('source-order',refresh_b)
            outcomes.append(reordered)
            if liked and reordered:
                outcomes.append(attempt('favorite-after-reorder',lambda:note('favorite-after-reorder',rows=preservation())))
            phase='refused'
            rejected=attempt('refused-refresh',refresh_b)
            outcomes.append(rejected)
            def retained():
                rows=disk()
                if not any(r==['refused','B-list',503] for r in data['requests']):raise RuntimeError('Réponse 503 non observée')
                if {q['variant'] for q in rows if q['source']=='B'}!={'SD','HD'}:raise RuntimeError('Ancienne source B incomplète')
                note('retained-after-503',rows=rows)
            if rejected:outcomes.append(attempt('retained-after-503',retained))
            if liked:outcomes.append(attempt('reopen-favorite',play_favorite))
        passed=all(outcomes) and imported_b
        note('complete' if passed else 'partial',success=passed)
        if not passed:raise SystemExit(1)
    finally:server.shutdown()
