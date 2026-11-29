"""Compare the LAB's displayed synthetic device code with a fresh foreground clipboard."""
from pathlib import Path
import csv,hashlib,io,json,re,subprocess,sys,time
from labui import PACKAGE,tree,launch,label,tap
from installed_apk import installed_digest
import os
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
def wait_value(read,seconds):
    stop=time.monotonic()+seconds
    while time.monotonic()<stop:
        v=read()
        if v is not None:return v
        time.sleep(.35)
    return None
def ordinary(pattern):
    return next((n for n in nodes() if n.get('package')==PACKAGE and pattern.search(label(n))),None)
def clipboard_stage(mode,expected=None):
    cmd('shell','am','force-stop','seven.motion.labcontact')
    args=['shell','am','start','-n',helper,'--es','mode',mode]
    if expected:args.extend(['--es','expected',expected])
    cmd(*args)
    statuses={'FIXTURE-READY','EXACT-MATCH','CLIPBOARD-EMPTY','DIFFERENT','CHECK-UNAVAILABLE'}
    return wait_value(lambda:next((n.get('text') for n in nodes() if n.get('package')=='seven.motion.labcontact' and n.get('text') in statuses),None),18)
def screen_words():
    raw=subprocess.check_output(['adb','exec-out','screencap','-p'],timeout=10)
    with Image.open(io.BytesIO(raw)) as im:w,h=im.size
    probe=subprocess.run(['tesseract','stdin','stdout','--psm','11','tsv'],input=raw,capture_output=True,timeout=12)
    results=[]
    for row in csv.DictReader(io.StringIO(probe.stdout.decode(errors='replace')),delimiter='\t'):
        if row.get('text','').strip():
            results.append((row['text'].casefold(),(int(row['left'])+int(row['width'])/2)/w,(int(row['top'])+int(row['height'])/2)/h))
    return results
def go_home():
    launch()
    return wait_value(lambda:ordinary(CODE),35)
def check_copy(rot):
    cmd('shell','settings','put','system','accelerometer_rotation','0')
    cmd('shell','settings','put','system','user_rotation',str(rot))
    if clipboard_stage('reset')!='FIXTURE-READY':
        save('copie',rotation=rot,etat='initialisation du témoin manquante');return
    row=go_home()
    if row is None:
        save('copie',rotation=rot,etat='code non atteint');return
    code=CODE.search(label(row)).group()
    candidates=[n for n in nodes() if n.get('package')==PACKAGE and n.get('enabled')=='true' and CODE.search(label(n)) and n.get('class')=='android.widget.Button']
    tap(candidates[0] if candidates else row)
    time.sleep(1.1)
    check=clipboard_stage('compare',hashlib.sha256(code.encode()).hexdigest())
    save('copie',rotation=rot,format_valide=True,commande_touchee=True,comparaison=check,caracteres=len(code),egalite=check=='EXACT-MATCH')
def support():
    if go_home() is None:return save('assistance',etat='accueil non atteint')
    size=cmd('shell','wm','size');dims=re.findall(r'(\d+)x(\d+)',size);w,h=map(int,dims[-1])
    found=wait_value(lambda:next(((x,y) for word,x,y in screen_words() if word.strip('.,') in ('support','assistance')),None),24)
    if not found:return save('assistance',etat='libellé non localisé en pixels')
    x,y=found;cmd('shell','input','tap',str(round(w*x)),str(round(h*y)))
    start=time.monotonic()
    def choices():
        icons=[label(n).casefold() for n in nodes() if n.get('package')==PACKAGE]
        words=' '.join(z[0] for z in screen_words()+[])
        txt=' '.join(icons)+' '+words
        return True if re.search('instant messag|message instantan',txt) and re.search('phone call|appel téléphon',txt) else None
    ok=wait_value(choices,26)
    duration=round(time.monotonic()-start,3)
    if ok:cmd('shell','input','keyevent','KEYCODE_BACK')
    home=wait_value(lambda:ordinary(CODE),12) if ok else None
    save('assistance',libelle_touche=True,choix_message_et_appel=bool(ok),delai_s=duration,retour_accueil=home is not None)
assert cmd('shell','getprop','ro.kernel.qemu')=='1'
actual=installed_digest(PACKAGE)
assert actual=='bffa21d59ecd0826540486c179a493f7d75368c525bffcd0747c1eaa69c4ac4c'
save('installation',digest=actual,api=cmd('shell','getprop','ro.build.version.sdk'))
for angle in (0,1):
    try:check_copy(angle)
    except Exception as exc:save('copie',rotation=angle,erreur_du_pilote=type(exc).__name__)
cmd('shell','settings','put','system','user_rotation','0')
try:support()
except Exception as exc:save('assistance',erreur_du_pilote=type(exc).__name__)
