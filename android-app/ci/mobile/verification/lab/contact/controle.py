"""Compare the LAB's displayed synthetic device code with a fresh foreground clipboard."""
from pathlib import Path
import csv,hashlib,io,json,re,subprocess,sys,time
from labui import PACKAGE,tree,launch,label,tap
from installed_apk import installed_digest
import os,secrets,tempfile
from PIL import Image
apk,out=Path(sys.argv[1]),Path(sys.argv[2]);out.mkdir(exist_ok=True,parents=True)
CODE=re.compile(r'(?<![A-Z0-9])MK(?::[0-9A-F]{2}){5}(?![0-9A-F:])',re.I)
helper='seven.motion.labcontact/.Compare'
def cmd(*args):
    return subprocess.check_output(['adb',*args],timeout=19,stderr=subprocess.DEVNULL,text=True).strip()
def save(stage,**obs):
    with (out/'contact-et-copie.jsonl').open('a') as f:f.write(json.dumps(dict(stage=stage,**obs),ensure_ascii=False)+'\n')
def nodes():
    try:return list(tree().iter('node'))
    except Exception:return []
    finally:
        if os.environ.get('SEVEN_ACCESSIBILITY')=='0':
            subprocess.run(['adb','shell','rm','-f','/data/local/tmp/seven-lab-ui.xml'],capture_output=True,timeout=5)
def wait_value(read,seconds):
    stop=time.monotonic()+seconds
    while time.monotonic()<stop:
        try:v=read()
        except (TimeoutError,subprocess.SubprocessError,OSError,ValueError):v=None
        if v is not None:return v
        time.sleep(.35)
    return None
def ordinary(pattern):
    return next((n for n in nodes() if n.get('package')==PACKAGE and pattern.search(label(n))),None)
def clipboard_stage(mode,expected=None):
    operation=secrets.token_hex(12)
    args=['shell','am','start','-W','-f','0x10008000','-n',helper,
          '--es','mode',mode,'--es','operation',operation]
    if expected:args.extend(['--es','expected',expected])
    # The isolated test helper writes only the verdict for this exact foreground activity.
    # Its one-use receipt cannot be confused with the previous accessibility window.
    cmd(*args)
    filename='/data/user/0/seven.motion.labcontact/files/receipt-'+operation
    statuses={'FIXTURE-READY'} if mode=='reset' else {
        'EXACT-MATCH','CLIPBOARD-EMPTY','SENTINEL-UNCHANGED','OTHER-VALID-CODE','OTHER-FORMAT','CHECK-UNAVAILABLE'}
    def verdict():
        r=subprocess.run(['adb','exec-out','cat',filename],stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL,timeout=4)
        value=r.stdout.decode('ascii',errors='ignore').strip()
        return value if not r.returncode and value in statuses else None
    try:return wait_value(verdict,20)
    finally:subprocess.run(['adb','shell','rm','-f',filename],capture_output=True,timeout=5)
def current_png():
    # The emulator composition contains Flutter and the system front window. The
    # private shared-memory file is removed before any OCR or logging occurs.
    with tempfile.TemporaryDirectory(dir='/dev/shm') as td:
        try:
            res=subprocess.run(['adb','emu','screenrecord','screenshot',td],capture_output=True,timeout=5)
            if not res.returncode and b'KO' not in res.stdout:
                end=time.monotonic()+1.4
                while time.monotonic()<end:
                    for file in Path(td).glob('*.png'):
                        raw=file.read_bytes()
                        if raw.endswith(b'IEND\xaeB\x60\x82'):return raw
                    time.sleep(.04)
        except (OSError,subprocess.SubprocessError):pass
    return subprocess.check_output(['adb','exec-out','screencap','-p'],timeout=8)
def screen_state():
    raw=current_png()
    with Image.open(io.BytesIO(raw)) as im:w,h=im.size
    probe=subprocess.run(['tesseract','stdin','stdout','--psm','11','tsv'],input=raw,capture_output=True,timeout=12)
    results=[]
    for row in csv.DictReader(io.StringIO(probe.stdout.decode(errors='replace')),delimiter='\t'):
        if row.get('text','').strip():
            results.append((row['text'].casefold(),(int(row['left'])+int(row['width'])/2)/w,(int(row['top'])+int(row['height'])/2)/h))
    return (w,h),results
def screen_words():
    return screen_state()[1]
def bounds(node):
    r=tuple(int(v) for v in re.findall(r'-?\d+',node.get('bounds','')))
    return r if len(r)==4 and r[2]>r[0] and r[3]>r[1] else None
def clickable(ns,regex):
    targets=[]
    for n in ns:
        r=bounds(n)
        if n.get('package')!=PACKAGE or n.get('enabled')!='true' or r is None:continue
        if not regex.search(label(n)):continue
        if n.get('clickable')=='true' or n.get('class')=='android.widget.Button':
            targets.append(((r[2]-r[0])*(r[3]-r[1]),n))
    if targets:return min(targets,key=lambda v:v[0])[1]
def home_code(ns):
    n=clickable(ns,CODE)
    if n is not None:return ('bouton Android',CODE.search(label(n)).group(),n)
    # Check that the actual displayed code is retained by a small actionable
    # parent when Flutter exposes it as a separate non-clickable text node.
    for leaf in ns:
        r=bounds(leaf)
        if leaf.get('package')!=PACKAGE or r is None:continue
        m=CODE.search(label(leaf))
        if not m:continue
        cx,cy=(r[0]+r[2])//2,(r[1]+r[3])//2
        matches=[]
        for n in ns:
            box=bounds(n)
            if (n.get('package')!=PACKAGE or n.get('clickable')!='true' or box is None):continue
            a,b,c,d=box
            if a<=cx<c and b<=cy<d and c-a<(r[2]-r[0])*2.8 and d-b<(r[3]-r[1])*4.5:
                matches.append(((c-a)*(d-b),n))
        if matches:return ('parent du texte visible',m.group(),min(matches,key=lambda q:q[0])[1])
    return None
def logical_dims(screenshot):
    sizes=re.findall(r'(\d+)x(\d+)',cmd('shell','wm','size'))
    a,b=map(int,sizes[-1]);w,h=screenshot
    return (min(a,b),max(a,b)) if w<h else (max(a,b),min(a,b))
def actual_screen():
    with Image.open(io.BytesIO(current_png())) as im:return im.size
def visible_home():
    ns=nodes()
    known={match.group() for n in ns if n.get('package')==PACKAGE for match in CODE.finditer(label(n))}
    found=home_code(ns)
    if found is not None:return found
    # No screenshots, accessibility XML, code, digest of the code or raw clipboard are logged.
    size,words=screen_state()
    for word,x,y in words:
        m=CODE.search(word)
        if m:
            w,h=logical_dims(size)
            return ('texte sémantique et bouton localisé en pixels' if len(known)==1 else 'texte rendu sur le bouton Copier',
                    next(iter(known)) if len(known)==1 else m.group().upper(),(round(w*x),round(h*y)))
    return None
def app_front():
    rs=cmd('shell','dumpsys','activity','activities')
    return any(PACKAGE+'/' in line for line in rs.splitlines() if 'mResumedActivity' in line or 'topResumedActivity' in line or 'ResumedActivity:' in line)
def static_landmarks():
    try:
        size,words=screen_state()
        allow={'support','assistance','7','motion','m3u','xtream','app','code','copy','copier','playlist','radio','wait','allow','settings','sources','add','channels','interface','ui','system','later','continue','home','accueil','list','device'}
        return sorted({word.strip('.,:!?()').lower() for word,x,y in words} & allow)
    except Exception:return []
def clear_system_dialog():
    size,words=screen_state();phrase=' '.join(w for w,x,y in words).casefold()
    if any(name in phrase for name in ('system ui','permission controller')) and ('respond' in phrase or 'répond' in phrase):
        n=next(((x,y) for w,x,y in words if w.strip('., ').lower() in ('wait','attendre')),None)
        if n:
            wi,he=logical_dims(size);cmd('shell','input','tap',str(round(n[0]*wi)),str(round(n[1]*he)));return True
    ns=nodes()
    for n in ns:
        if n.get('package') in ('com.android.permissioncontroller','com.google.android.permissioncontroller') and re.fullmatch("(?i)don.t allow|refuser|not now",label(n).strip()):
            tap(n);return True
    return False
def start_clean():
    # Relaunch normally from Android. Repeated force-stops could activate a boot
    # recovery path unrelated to copying a visible code.
    launch()
    wait_value(lambda:True if app_front() else None,16)
    try:clear_system_dialog()
    except (OSError,subprocess.SubprocessError,ValueError):pass
def scroll_viewport(direction):
    if not app_front():return
    sw,sh=logical_dims(actual_screen())
    # The empty landing page is a vertical SingleChildScrollView in the shipped app.
    args=[round(sw*.51),round(sh*(.78 if direction=='next' else .34)),round(sw*.51),round(sh*(.34 if direction=='next' else .78)),340]
    cmd('shell','input','swipe',*map(str,args))
def find_with_scroll(read):
    for idx in range(4):
        found=wait_value(read,7 if idx==0 else 4)
        if found is not None:return found
        if idx<3:
            try:
                if not clear_system_dialog():scroll_viewport(('next','previous','next')[idx])
            except (OSError,subprocess.SubprocessError,ValueError):pass
    return None
def go_home():
    start_clean()
    return find_with_scroll(visible_home)
def exact_ui_text():
    ns=nodes()
    known={m.group() for n in ns if n.get('package')==PACKAGE for m in CODE.finditer(label(n))}
    return next(iter(known)) if len(known)==1 else None
def check_copy(rot):
    cmd('shell','settings','put','system','accelerometer_rotation','0')
    cmd('shell','settings','put','system','user_rotation',str(rot))
    if clipboard_stage('reset')!='FIXTURE-READY':
        save('copie',rotation=rot,etat='initialisation du témoin manquante');return
    # A round trip through the real app with no Copy action isolates clipboard observer faults.
    start_clean()
    neutral_hash=hashlib.sha256(b'seven-motion-fixture-empty').hexdigest()
    calibration=clipboard_stage('calibration',neutral_hash)
    save('temoin',rotation=rot,calibration=calibration)
    if calibration!='EXACT-MATCH':
        save('copie',rotation=rot,etat='collage du témoin non confirmé');return
    found=go_home()
    if found is None:
        save('copie',rotation=rot,etat='code non atteint',reperes_statiques=static_landmarks());return
    before=actual_screen()
    correct_orientation=(before[0]>before[1])==bool(rot)
    kind,code,control=found
    semantic=exact_ui_text()
    if semantic is not None:code=semantic
    proof='libellé Android de l’écran' if semantic is not None or 'Android' in kind or 'parent' in kind or 'sémantique' in kind else 'OCR du code visible'
    if isinstance(control,tuple):cmd('shell','input','tap',str(control[0]),str(control[1]))
    else:tap(control)
    time.sleep(.65)
    check=clipboard_stage('compare',hashlib.sha256(code.encode()).hexdigest())
    save('copie',rotation=rot,orientation_observee='paysage' if before[0]>before[1] else 'portrait',
         orientation_conforme=correct_orientation,format_valide=True,commande_touchee=True,mode_cible=kind,
         comparaison=check,comparateur='collage Android dans une zone locale masquée',lecture_attendue=proof,caracteres=len(code),egalite=check=='EXACT-MATCH')
def support():
    rx=re.compile(r'(?im)^\s*(Support|Assistance)\s*$')
    def action(method):
        if method=='bouton Android':
            n=clickable(nodes(),rx)
            return n
        size,words=screen_state()
        for word,x,y in words:
            if rx.fullmatch(word.strip('., ')):
                w,h=logical_dims(size);return (round(w*x),round(h*y))
    def matches(txt):
        return bool(re.search('instant messag|message instantan',txt,re.I) and re.search('phone call|appel téléphon',txt,re.I))
    def choices():
        ns=[label(n) for n in nodes() if n.get('package')==PACKAGE]
        if matches(' '.join(ns)):return True
        words=' '.join(w for w,x,y in screen_words())
        return True if matches(words) else None
    attempts=[]
    for mode in ['bouton Android','libellé rendu']:
        start_clean()
        found=find_with_scroll(lambda:action(mode))
        if found is None:
            attempts.append([mode,'non localisé']);continue
        if isinstance(found,tuple):cmd('shell','input','tap',str(found[0]),str(found[1]))
        else:tap(found)
        start=time.monotonic();ok=wait_value(choices,14);duration=round(time.monotonic()-start,3)
        if ok:
            buttons=[];ns=nodes()
            for name,pattern in [('message',r'instant messag|message instantan'),('appel',r'phone call|appel téléphon')]:
                if clickable(ns,re.compile(pattern,re.I)) is not None:buttons.append(name)
            cmd('shell','input','keyevent','KEYCODE_BACK')
            home=wait_value(lambda: (action('bouton Android') is not None or action('libellé rendu') is not None) if not choices() else None,18)
            save('assistance',libelle_touche=True,mode_cible=mode,choix_message_et_appel=True,
                 options_semantiques_cliquables=buttons,delai_s=duration,retour_accueil=bool(home));return
        attempts.append([mode,'aucun panneau identifié'])
    save('assistance',essais_controles=attempts,reperes_statiques=static_landmarks(),choix_message_et_appel=False,retour_accueil=False)
assert cmd('shell','getprop','ro.kernel.qemu')=='1'
actual=installed_digest(PACKAGE)
assert actual=='bffa21d59ecd0826540486c179a493f7d75368c525bffcd0747c1eaa69c4ac4c'
api=cmd('shell','getprop','ro.build.version.sdk')
save('installation',digest=actual,api=api,api_demandee=os.environ['SEVEN_API'])
assert api==os.environ['SEVEN_API'], 'Android actual API does not match requested API'
cmd('shell','settings','put','system','user_rotation','0')
try:support()
except Exception as exc:save('assistance',erreur_du_pilote=type(exc).__name__)
for angle in (0,1):
    try:check_copy(angle)
    except Exception as exc:save('copie',rotation=angle,erreur_du_pilote=type(exc).__name__)
cmd('shell','settings','put','system','user_rotation','0')

