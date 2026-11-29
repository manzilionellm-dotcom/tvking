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
