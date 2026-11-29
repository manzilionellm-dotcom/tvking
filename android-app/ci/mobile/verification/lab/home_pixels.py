"""Tap the compiled app's Favorites tab and look for the real seeded item in screen pixels."""
from pathlib import Path
import csv,hashlib,importlib.util,io,json,os,re,shutil,subprocess,sys,time
from PIL import Image,ImageOps
from installed_apk import installed_digest
import labui
here=Path(__file__).parent
spec=importlib.util.spec_from_file_location('stable',here/'startup-stable.py');stable=importlib.util.module_from_spec(spec);spec.loader.exec_module(stable)
base,after,out=map(Path,sys.argv[1:])
pkg='com.manzilionellm.tvking.lab';out.mkdir(parents=True,exist_ok=True)
def emit(stage,**fields):
 with (out/'optical-startup.jsonl').open('a') as f:f.write(json.dumps(dict(stage=stage,**fields),ensure_ascii=False)+'\n')
def read(*args):
 try:return subprocess.check_output(['adb',*args],timeout=12,stderr=subprocess.DEVNULL,text=True).strip()
 except (OSError,subprocess.SubprocessError):return ''
def capture():
 f=out/'current.png'
 try:
  data=subprocess.check_output(['adb','exec-out','screencap','-p'],timeout=7)
  im=Image.open(io.BytesIO(data));im.load();im.save(f)
 except (OSError,subprocess.SubprocessError):
  if f.is_file():f.unlink()
  r=read('emu','screenrecord','screenshot',str(f.resolve()))
  if not f.is_file():return None
  im=Image.open(f);im.load()
 return im
def words(im):
 resized=ImageOps.grayscale(im);resized.thumbnail((650,1160))
 bw=io.BytesIO();resized.save(bw,format='PNG')
 try:p=subprocess.run(['tesseract','stdin','stdout','--psm','11','tsv'],input=bw.getvalue(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=7,check=True)
 except (OSError,subprocess.SubprocessError):return []
 data=[]
 for row in csv.DictReader(io.StringIO(p.stdout.decode(errors='replace')),delimiter='\t'):
  if not row.get('text','').strip():continue
  text=row['text'].casefold().strip('.,·:|!()')
  x=(int(row['left'])+int(row['width'])/2)/resized.width;y=(int(row['top'])+int(row['height'])/2)/resized.height
  data.append((text,x,y))
 return data
def pixel_trial(edition,mode,n,component):
 if mode=='cold':read('shell','am','force-stop',pkg)
 else:read('shell','input','keyevent','KEYCODE_HOME');time.sleep(.6)
 # Keep the screen trial usable if this Android version drops an optional log call.
 clock=read('shell','date','+%s')
 epoch=clock+'.000' if re.fullmatch(r'\d{9,12}',clock) else None
 t=time.monotonic()
 try:
  stable.launch(component)
 except (OSError,subprocess.SubprocessError,RuntimeError) as error:
  emit('essai',edition=edition,mode=mode,n=n,success=False,confirmed_s=None,last_s=time.monotonic()-t,phase='commande de lancement',exception=type(error).__name__,diagnostic={'scope':'lancement non confirmé'})
  return
 current_pid=read('shell','pidof',pkg);tap_time=None;method=None;seen=set();successful=False;captures=0;first_pre=False;checkpoint=n in (1,5,15,30)
 while time.monotonic()-t<65:
  im=capture()
  if im is None:continue
  captures+=1;items=words(im);now=time.monotonic()-t
  text=' '.join(x[0] for x in items);seen.update(w for w in ['favorites','favoris','fixture','seven','home','search','sport','responding','launcher','wait'] if w in text)
  if checkpoint and not first_pre and ('fixture' in text or now>12):
   im.save(out/f'{edition}-{mode}-{n}-avant.png');first_pre=True
  heading=any(w in ('favorites','favoris') and y<.37 for w,x,y in items)
  fixture=bool(re.search(r'fixture\s+seven|seven\s+a\b',text))
  if tap_time is not None and heading and fixture:
   if checkpoint:im.save(out/f'{edition}-{mode}-{n}-destination.png')
   successful=True;break
  button=next(((x,y) for w,x,y in items if w in ('favorites','favoris') and y>.73),None)
  if tap_time is None and (button or (now>14 and re.search(r'(?:mCurrentFocus|mFocusedApp)[^\n]*'+re.escape(pkg)+r'/',read('shell','dumpsys','window','windows')) and ('home' in text or 'search' in text or 'sport' in text))):
   x,y=button or (340.5/1080,1672/1920)
   tap_time=time.monotonic()-t;method='OCR du libellé' if button else 'centre du bouton mesuré sur le témoin'
   if checkpoint:im.save(out/f'{edition}-{mode}-{n}-toucher.png')
   read('shell','input','tap',str(round(x*im.width)),str(round(y*im.height)))
  if time.monotonic()-t>61:im.save(out/f'{edition}-{mode}-{n}-fin.png')
 elapsed=time.monotonic()-t
 native={'scope':'journal Android horodaté indisponible'}
 if epoch is not None:
  try:
   native=stable.diagnostic(pkg,epoch,current_pid)
   native['clock_source']='Android, secondes'
  except (OSError,RuntimeError,subprocess.SubprocessError):
   pass
 emit('essai',edition=edition,mode=mode,n=n,success=successful,touch_s=tap_time,confirmed_s=elapsed if successful else None,last_s=elapsed,captures=captures,labels=sorted(seen),method=method,diagnostic=native,pid_after=read('shell','pidof',pkg))
 if successful:read('shell','input','keyevent','KEYCODE_BACK')
def inspect():
 return dict(uid=read('shell','stat','-c','%u','/data/user/0/'+pkg), counts=read('shell','/data/local/tmp/seven-lab-compat','verify','/data/user/0/'+pkg+'/app_flutter/tv_king.db'))
assert read('shell','getprop','ro.build.version.sdk')==os.environ['SEVEN_API']
read('shell','wm','size','1080x1920');read('shell','wm','density','420');component=stable.activity(pkg)

edition=os.environ['QA_EDITION']
file=base
ident=dict(package=pkg,component=component)
expected=hashlib.file_digest(file.open('rb'),'sha256').hexdigest()
assert installed_digest(pkg)==expected
stable.fixture_db('seed',ident)
emit('identite',edition=edition,digest=expected,computed=installed_digest(pkg),**inspect())
for n in range(1,int(os.environ['SEVEN_TRIALS'])+1):
 for mode in ('cold','warm'):
  pixel_trial(edition,mode,n,component)
emit('donnees',edition=edition,**stable.fixture_db('verify',ident),**inspect())
rows=[json.loads(line) for line in (out/'optical-startup.jsonl').read_text().splitlines() if line]
trials=[row for row in rows if row['stage']=='essai']
if len(trials)!=2*int(os.environ['SEVEN_TRIALS']): raise RuntimeError('Nombre de lancements incomplet')
