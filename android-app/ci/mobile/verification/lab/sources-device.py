"""Drive a real installation through two personal lists and a refused refresh."""
import hashlib,http.server,json,os,re,subprocess,sys,threading,time,traceback,csv,io
from pathlib import Path
from urllib.parse import urlsplit
from labui import adb,tap,tree,launch,PACKAGE,isolate_app,postpone_optimizer,accessibility,fields,ime_shown,permit_cellular
from screen_audit import snapshot,forensic_state
from process_exit import guest_exit
from xml.etree import ElementTree as ET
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
source_pid=None
launch_epoch=None
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=='/health':
            self.send_response(200);self.send_header('Content-Length','2');self.end_headers();self.wfile.write(b'OK');return
        if re.fullmatch(r'/[AB]\.m3u',path):
            s=path[1];code=503 if s=='B' and phase=='refused' else 200
            vs=['SD','HD'] if phase=='original' else ['HD','SD']
            body=('#EXTM3U\n'+''.join(f'#EXTINF:-1 tvg-id="seven.dup" group-title="SEVENSOURCE{s}",Station Seven\n{base}/media/{s}/{v}.ts\n' for v in vs)).encode() if code==200 else b'Test source temporarily unavailable'
            data['requests'].append([phase,s+'-list',code]);mime='application/vnd.apple.mpegurl'
        elif re.fullmatch(r'/media/[AB]/(?:SD|HD)\.ts',path):
            code=200;body=(Path(os.environ['RUNNER_TEMP'])/'seven-sources.ts').read_bytes();mime='video/mp2t';data['requests'].append([phase,'/'.join(path.split('/')[-2:]),code])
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
    global source_pid,launch_epoch
    adb('shell','am','force-stop',PACKAGE)
    # Logcat's own clock identifies every short-lived launch, even if pidof
    # is already empty when Accessibility reports a return to the launcher.
    token='sources_'+str(time.monotonic_ns())
    adb('shell','log','-t','SevenSourcesTrial',token)
    anchors=adb('logcat','-d','-v','epoch','-s','SevenSourcesTrial:I','*:S')
    launch_epoch=next((re.match(r'\s*(\d+\.\d+)',line)[1] for line in reversed(anchors.splitlines())
                       if token in line and re.match(r'\s*\d+\.\d+',line)),None)
    launch()
    source_pid=None
    for attempt in range(12):
        proc=subprocess.run(['adb','shell','pidof',PACKAGE],capture_output=True,text=True,timeout=5)
        if proc.stdout.strip().isdecimal():
            source_pid=proc.stdout.strip();break
        time.sleep(.12)
    postpone_optimizer()
    wait_result(lambda root:find(root,r'^(?:Add an M3U list|My own source|Ma source perso|Ajouter une liste M3U|Favorites|Favoris|Support|Assistance)$'),48)


def launch_detail():
    if not launch_epoch:return {}
    events=subprocess.run(['adb','logcat','-b','events','-d','-v','epoch','-T',launch_epoch,'am_proc_start:I','am_proc_died:I','am_crash:I','am_anr:I','*:S'],capture_output=True,text=True,timeout=15).stdout
    observed=[]
    for l in events.splitlines():
        if not re.search(re.escape(PACKAGE)+r'(?=[,\]\s])',l):continue
        m=re.search(r'\b(am_proc_start|am_proc_died|am_crash|am_anr)\s*:\s*\[\d+,(\d+)',l)
        if m:observed.append(dict(event=m[1],pid=m[2],epoch=l.split()[0]))
    candidates=[e['pid'] for e in observed if e['event']=='am_proc_start']
    p=candidates[-1] if candidates else source_pid
    return dict(from_epoch=launch_epoch,scoped_events=observed,process=guest_exit(adb,PACKAGE,p))


def rendered_labels():
    from PIL import Image
    png=subprocess.check_output(['adb','exec-out','screencap','-p'],timeout=12)
    im=Image.open(io.BytesIO(png));width,height=im.size
    im.thumbnail((650,1180));fx=width/im.width;fy=height/im.height
    scaled=io.BytesIO();im.save(scaled,format='PNG')
    result=subprocess.run(['tesseract','stdin','stdout','--psm','11','tsv'],input=scaled.getvalue(),stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,timeout=24,check=True,env=dict(os.environ,OMP_THREAD_LIMIT="1"))
    grouped={}
    for word in csv.DictReader(io.StringIO(result.stdout.decode()),delimiter='\t'):
        label=word['text'].strip()
        if not label:continue
        key=tuple(word[k] for k in ('block_num','par_num','line_num'))
        x,y,dx,dy=[int(word[k]) for k in ('left','top','width','height')]
        grouped.setdefault(key,[]).append((label,(round(x*fx),round(y*fy),round((x+dx)*fx),round((y+dy)*fy))))
    found=[]
    for words in grouped.values():
        fields=[t[0] for t in words]
        line=' '.join(fields)
        codes=['My playlists','Mes playlists','Listes de lecture','Settings','Paramètres','SEVENSOURCEB','SevenB','B.m3u','Resync','Re-sync']
        for code in codes:
            if not re.search(re.escape(code),line,re.I):continue
            # A synthetic URL is turned into its basename; all other text stays in memory.
            x1=min(v[1][0] for v in words);top=min(v[1][1] for v in words)
            x2=max(v[1][2] for v in words);bottom=max(v[1][3] for v in words)
            found.append((code,(x1,top,x2,bottom)))
    return width,height,found


def choose_scrolling(pattern):
    display=list(map(int,re.findall(r'(\d+)x(\d+)',adb('shell','wm','size'))[-1]))
    height=display[1]
    for step in range(12):
        try:r=tree()
        except (OSError,ET.ParseError,subprocess.SubprocessError):r=ET.Element('hierarchy')
        node=find(r,pattern)
        if node is not None:
            left,top,right,bottom=bounds(node)
            y=(top+bottom)//2
            if height*.08<y<height*.87 and bottom>top:
                adb('shell','input','tap',str((left+right)//2),str(y))
                note('visible-menu-row-tapped',bounds=[left,top,right,bottom])
                return
        app=[bounds(n) for n in r.iter('node') if n.get('package')==PACKAGE]
        screen=None
        if not app or step>=2:
            try:
                w,h,screen=rendered_labels()
                rendered=[(n,b) for n,b in screen if re.search(pattern,n,re.I) and b[3]<h*.9]
                if rendered:
                    name,box=rendered[0]
                    adb('shell','input','tap',str((box[0]+box[2])//2),str((box[1]+box[3])//2))
                    note('rendered-menu-selection',label=name,bounds=list(box))
                    return
            except (OSError,ValueError,subprocess.SubprocessError):pass
        if app:
            w=max(q[2] for q in app);h=max(q[3] for q in app)
        elif screen is None:time.sleep(.5);continue
        if step==0:time.sleep(.8);continue
        adb('shell','input','swipe',str(w//2),str(h*75//100),str(w//2),str(h*38//100),'370')
        time.sleep(.5)
    raise TimeoutError('fixture menu missing')


def manager_visible():
    def visible(root):
        return find(root,r'(?:^|\n)(?:Re-sync|Resynchroniser|Re-synchroniser)(?:$|\n)') is not None and find(root,r'/B\.m3u|(?:^|\n)SevenB(?:$|\n)') is not None
    try:
        if wait_result(lambda r:True if visible(r) else None,4):return True
    except (OSError,TimeoutError,ET.ParseError,subprocess.SubprocessError):pass
    try:
        _,_,observed=rendered_labels();labels={s for s,_ in observed}
        return 'SevenB' in labels and bool(labels.intersection({'My playlists','Mes playlists','Listes de lecture'}))
    except (OSError,RuntimeError,ValueError,ET.ParseError,subprocess.SubprocessError):return False

def manage():
    if manager_visible():return
    home()
    root=tree()
    account=find(root,r'(?:^|\n)(?:My account|Mon compte)(?:$|\n)')
    if account is not None:
        tap(account);note('open-account',method='semantic-button')
    else:
        # Actual compiled header ends immediately above the device actions,
        # with the account icon at the far right (12dp inset + 24dp radius).
        # The next route must independently expose the Settings entry.
        device=exact(r"This device.s address|Adresse .*appareil")
        boxes=[bounds(n) for n in root.iter('node') if n.get('package')==PACKAGE]
        width=max(b[2] for b in boxes)
        density=int(re.findall(r'\d+',adb('shell','wm','density'))[-1])/160
        x=round(width-36*density);y=round(bounds(device)[1]-36*density)
        if y<round(24*density) or y>round(100*density):raise RuntimeError('Header geometry not verified')
        adb('shell','input','tap',str(x),str(y))
        note('open-account',method='compiled-header-right-of-source-switcher',tap=[x,y])
    choose_scrolling(r'(?:^|\n)(?:Settings|Paramètres)(?:$|\n)')
    note('open-settings')
    row=r"List of IPTV sources|Liste des sources IPTV|(?:^|\n)(?:My playlists|Mes playlists)(?:$|\n)"
    for attempt in range(3):
        choose_scrolling(row)
        if manager_visible():
            note('open-playlist-manager',verified='actual source B row and manager control');return
        note('settings-row-still-open',attempt=attempt+1)
    raise TimeoutError('Tapping My playlists did not reveal the B source manager')
def write_fixture_field(index,value):
    def ordered(root):
        return sorted((node for node in root.iter('node') if node.get('package')==PACKAGE
            and node.get('class')=='android.widget.EditText' and node.get('enabled')=='true'),
            key=lambda node:bounds(node)[1])
    rows=wait_result(lambda root: ordered(root) if len(ordered(root))==2 else None,25)
    tap(rows[index])
    def targeted(root):
        nodes=ordered(root)
        return nodes[index] if len(nodes)==2 and nodes[index].get('focused')=='true' else None
    wait_result(targeted,15)
    # Utiliser le clavier Android : un changement de texte virtuel peut être
    # visible dans les nœuds sans que le champ réellement actif soit le bon.
    adb('shell','input','text',value)
    def confirmed(root):
        nodes=ordered(root)
        return True if len(nodes)==2 and nodes[index].get('text')==value else None
    wait_result(confirmed,16)
    return True

def visible_keyboard(root):
    return any(n.get('package') in ('com.google.android.inputmethod.latin','com.android.inputmethod.latin')
               and bounds(n)[3]-bounds(n)[1]>120 for n in root.iter('node'))

def health():
    try:
        result=adb('shell','/data/local/tmp/seven-source-read','--fixture-health',timeout=7)
        return result.strip()=='fixture-200'
    except (OSError,subprocess.SubprocessError):return False

def enter(s):
    global source_pid
    if s=='A':
        home()
    else:
        # The normal customer action adds the second source from the populated
        # Home without a force-stop between successive submissions.
        try:
            exact(r'^Add$|^Ajouter$')
            note('same-home-before-B',process=adb('shell','pidof',PACKAGE))
        except (TimeoutError,subprocess.SubprocessError,ET.ParseError) as error:
            note('second-source-home-recovery',reason=type(error).__name__,diagnostic=launch_detail())
            home()
    source_pid=adb("shell","pidof",PACKAGE).strip()
    # L'accueil déjà peuplé remplace la grande tuile M3U par l'action
    # Ajouter dans la barre du bas. C'est elle qui rouvre la même feuille.
    if s=='B' and disk():
        button=exact(r'^Add$|^Ajouter$')
        tap(button)
        note('home-add-B')
    open_form('m3u')
    rows=fields(2,25)
    if len(rows)!=2:raise RuntimeError('Nombre inattendu de champs M3U')
    note('form-'+s,editable_fields=len(rows))
    write_fixture_field(1,'Seven'+s);note('name-'+s,verified=True)
    write_fixture_field(0,base+'/'+s+'.m3u');note('url-'+s,verified=True)
    if visible_keyboard(tree()):
        adb('shell','input','keyevent','KEYCODE_BACK')
        wait_result(lambda root: True if not visible_keyboard(root) and find(root,r'^My own source$') is not None else None,12)
    note('preflight-'+s,fixture_http=health())
    def submit(r):
        node=find(r,r'^Load my channels$|^Charger mes cha')
        if node is None:return None
        edits=sorted((n for n in r.iter('node') if n.get('package')==PACKAGE
                and n.get('class')=='android.widget.EditText'),key=lambda n:bounds(n)[1])
        if [n.get('text') for n in edits]!=[base+'/'+s+'.m3u','Seven'+s]:return None
        left,top,right,bottom=bounds(node)
        return node if right>left and bottom>top+10 else None
    btn=wait_result(submit,20)
    note('submit-'+s,values_verified=True,button_bounds=bounds(btn),ime_visible=ime_shown())
    tap(btn)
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
        target=find(root,r'/B\.m3u|(?:^|\n)SevenB(?:$|\n)')
        if target is None:return None
        choices=[n for n in root.iter('node') if n.get('package')==PACKAGE and re.search(r'(?:^|\n)(?:Re-sync|Resynchroniser|Re-synchroniser)(?:$|\n)',known(n),re.I)]
        if not choices:return None
        centre=lambda n:(bounds(n)[1]+bounds(n)[3])/2
        selected=min(choices,key=lambda n:abs(centre(n)-centre(target)))
        return selected if abs(centre(selected)-centre(target))<180 else None
    try:
        button=wait_result(matching,12)
        box=bounds(button);point=((box[0]+box[2])//2,(box[1]+box[3])//2)
        method='semantic-re-sync-and-B-source'
    except (OSError,TimeoutError,ET.ParseError,subprocess.SubprocessError):
        w,h,rendered=rendered_labels()
        names={s:b for s,b in rendered}
        if not set(names).intersection({'My playlists','Mes playlists','Listes de lecture'}) or not names.get('SevenB'):
            raise TimeoutError('B is not visible in the actual playlist manager')
        # The refresh button is the penultimate of four controls, to the left
        # of the trash control. Its vertical centre follows the source tile.
        density=int(re.findall(r'\d+',adb('shell','wm','density'))[-1])/160
        top=names['SevenB'][1]
        line=names.get('B.m3u')
        target_y=(top+line[3])//2 if line and top<line[3]<top+180 else round(top+19*density)
        point=(round(w-103*density),target_y);box=None;method='compiled-refresh-column-and-rendered-source-B'
    note('requested-replacement',source='B',phase=phase,via=method,bounds=box,point=point,old=disk())
    adb('shell','input','tap',str(point[0]),str(point[1]))
    wait_for(lambda:any(phase==v[0] and v[1]=='B-list' for v in data['requests']),55)
    time.sleep(4)
def play_favorite():
    home()
    navigation=exact(r'^Favorites$|^Favoris$')
    tap(navigation)
    def only_card(root):
        options=[n for n in root.iter('node') if n.get('package')==PACKAGE and
                 n.get('clickable')=='true' and re.search(r'(?:^|\n)LIVE(?:$|\n)',known(n),re.I)
                 and bounds(n)[2]-bounds(n)[0]>240]
        return options[0] if len(options)==1 else None
    card=wait_result(only_card,25)
    left,top,right,bottom=bounds(card)
    note('favorite-only-live-card',bounds=bounds(card))
    adb('shell','input','tap',str(left+(right-left)//3),str(top+(bottom-top)*2//3))
    permit_cellular(5)
    wait_for(lambda:any(phase==v[0] and v[1]=='B/HD.ts' for v in data['requests']),40)
    chosen={v[1] for v in data['requests'] if phase==v[0] and '/' in v[1]}
    if chosen!={'B/HD.ts'}:raise RuntimeError('Unexpected simultaneous homonymous source')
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
            stack=[dict(file=Path(x.filename).name,line=x.lineno,method=x.name) for x in traceback.extract_tb(error.__traceback__)[-5:]]
            note('incomplete',attempt=stage,error=type(error).__name__,stack=stack,screen=snapshot(),activity=forensic_state(),scoped_launch=launch_detail(),
                 process=guest_exit(adb,PACKAGE,source_pid),fixture_http=health())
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
        except (OSError,subprocess.SubprocessError,ValueError,ET.ParseError):pass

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
