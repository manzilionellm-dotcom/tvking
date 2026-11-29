"""Read the Android system's ANR of the measured app, retaining only public stack symbols."""
import datetime,json,os,re,subprocess,sys,time
from pathlib import Path
package='com.manzilionellm.tvking.lab'
def android(*args,timeout=10):
 try:
  ret=subprocess.run(['adb','shell',*args],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=timeout)
  return ret.stdout.decode(errors='replace') if ret.returncode==0 else ''
 except (OSError,subprocess.TimeoutExpired):return ''
def classify(line):
 for word in ('Input dispatching timed out','Broadcast of Intent','executing service','ContentProvider','no focused window','not responding'):
  if word.casefold() in line.casefold():return word
 return None
def stacks(text):
 matches=re.split(r'(?=^----- pid \d+ at )',text,flags=re.M)
 blk=next((m for m in matches if re.search(r'^Cmd line:\s*'+re.escape(package)+r'\s*$',m,re.M)),None)
 if blk is None:return None
 blk=blk.split('----- end ',1)[0]
 pid=re.search(r'^----- pid (\d+) at ([\d -]+[\d:.]+)',blk,re.M)
 result={'trace_pid':int(pid[1]) if pid else None,'android_dump_time':pid[2] if pid else None,'threads':[]}
 for t in re.split(r'(?=^")',blk,flags=re.M):
  h=re.match(r'^"([^"\n]+)"[^\n]*?\btid=(\d+)[^\n]*',t)
  if not h:continue
  name=h[1]
  if name not in ('main','RenderThread') and not re.search(r'(?:\.ui|\.raster|\.platform|\.io|FlutterJNI|DartWorker)$',name,re.I):continue
  syms=[]
  for line in t.splitlines()[1:]:
   m=re.match(r'^\s+at ([\w.$<>]+)\(([A-Za-z\d<>_.$:-]*)(?:\s*Native method)?\)',line)
   if m:syms.append(m[1]+'('+m[2]+')');continue
   m=re.search(r'\bnative:\s+#\d+\s+pc\s+[0-9a-fA-F]+\s+(\S+)(?:\s+\(([^)]+)\))?',line)
   if m:
    lib=m[1].split('/')[-1];code=m[2] or ''
    if re.fullmatch(r'[A-Za-z0-9_.+-]+',lib):
     syms.append(lib+' '+re.sub(r'[^a-zA-Z0-9_:~+.,<> -]','',code)[:118])
   if len(syms)>=25:break
  result['threads'].append({'name':name,'tid':int(h[2]),'state':h[0].rsplit(' ',1)[-1],'top_frames':syms})
 return result
def run(out):
 out=Path(out);out.mkdir(exist_ok=True,parents=True)
 log=subprocess.Popen(['adb','logcat','-b','events','-T','1','-v','epoch','am_anr:I','*:S'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
 for line in log.stdout:
  if 'am_anr' not in line or not re.search(r'(?<![\w.])'+re.escape(package)+r'(?![\w.])',line):continue
  bracket=line.partition('am_anr')[2]
  eventpid=re.search(r'\[\s*\d+\s*,\s*(\d+)\s*,\s*'+re.escape(package),bracket)
  identity=eventpid[1] if eventpid else None
  when=re.match(r'\s*(\d+\.\d+)',line)
  what={'utc_reporter':datetime.datetime.now(datetime.timezone.utc).isoformat(),'android_epoch_s':when[1] if when else None,'package':package,'event_pid':identity,'category':classify(line)}
  pkg=android('dumpsys','package',package)
  version=re.search(r'\bversionCode=(\d+)',pkg)
  what['installed_version_code_at_event']=int(version[1]) if version else None
  digests={1795900017:'d0048789f0194b25537feab1099ec0e3cc8bd56672fd7b20ac5c583d867d63ce',1795900016:'a3aa159676a467b477be35192d83fe88ebd38e26c7477a99059c475aedccac30'}
  what['matched_verified_install_sha']=digests.get(what['installed_version_code_at_event'])
  ts=(when[1] if when else str(time.time())).replace('.','-')
  p=out/('package-anr-'+ts+'.json')
  p.write_text(json.dumps(what,indent=2))
  until=time.monotonic()+75
  while time.monotonic()<until:
   paths=android('ls','-t','/data/anr').splitlines()[:5]
   for file in paths:
    if not re.fullmatch(r'(anr_[\w.-]+|traces\.txt)',file):continue
    raw=android('cat','/data/anr/'+file,timeout=18);r=stacks(raw)
    if r and (not identity or r['trace_pid']==int(identity)):
     what['art_trace']=r
     if not what['category']:what['category']=classify(raw[:600])
     what['same_pid_match']=bool(identity and r['trace_pid']==int(identity))
     break
   if what.get('art_trace',{}).get('threads'):break
   time.sleep(1)
  what['pid_present_after_sampling']=bool(android('pidof',package).strip())
  p.write_text(json.dumps(what,indent=2))
if __name__=='__main__':run(sys.argv[1])
