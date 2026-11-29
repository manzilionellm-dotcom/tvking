"""Independent Android event and main-thread witness; persist only public symbols and process scope."""
import hashlib,json,re,subprocess,sys,time
from pathlib import Path
out=Path(sys.argv[1]);out.parent.mkdir(parents=True,exist_ok=True)
APP='com.manzilionellm.tvking.lab'
KNOWN={APP,'com.android.systemui','com.google.android.apps.nexuslauncher','com.android.launcher3','system_server','com.google.android.gms','seven.motion.audit','com.android.settings','com.google.android.permissioncontroller'}
def scope(value):
    if not value:return None
    value=value.strip()
    if value in KNOWN:return value
    return 'other-'+hashlib.sha256(value.encode()).hexdigest()[:12]
def call(*args,timeout=8):
    try:return subprocess.run(['adb','shell',*args],capture_output=True,text=True,errors='replace',timeout=timeout).stdout
    except (OSError,subprocess.SubprocessError):return ''
def emit(kind,**k):
    with out.open('a') as f:f.write(json.dumps(dict(event=kind,t=time.monotonic(),**k))+'\n')
def extract(trace,target):
    results=[];process=None;active=False
    for line in trace.splitlines():
        if line.startswith('Cmd line: '):process=line[10:].strip();active=False
        if line.startswith('"'):
            active=process==target and line.startswith('"main" ')
        if not active:continue
        method=re.search(r'^\s+at ([a-zA-Z0-9_.$<>]+)\(',line)
        native=re.search(r'\b(lib[a-zA-Z0-9_.+-]+\.so)\b',line)
        if method:results.append(method[1])
        elif native:results.append(native[1])
        if len(results)==18:break
    return results
def witness(target):
    history=call('dumpsys','activity','lastanr',timeout=12)
    cause=next((s for s in ('Input dispatching timed out','executing service','Broadcast of Intent','ContentProvider','No focused window','Application does not have a focused window') if s.lower() in history.lower()),None)
    named=re.search(r'ANR in ([\w.:]+)',history)
    last=scope(named[1]) if named else None
    traces=call('ls','-1t','/data/anr').splitlines()
    for name in traces[:3]:
        if not re.fullmatch(r'(?:anr_[\w.-]+|traces\.txt)',name):continue
        samples=extract(call('cat','/data/anr/'+name,timeout=14),target)
        if samples:return cause,last,samples
    return cause,last,[]
seen=set();start=time.monotonic();disconnected=0
while time.monotonic()-start<3300:
    ev=call('logcat','-b','events','-d','-v','epoch','am_anr:I','am_crash:I','*:S')
    if not ev and call('getprop','sys.boot_completed').strip()!='1':disconnected+=1
    else:disconnected=0
    if disconnected>=3:break
    for line in ev.splitlines():
        m=re.search(r'^(\d+\.\d+).*?\b(am_anr|am_crash)\s*:\s*\[\d+,\s*(\d+),\s*([^,\]]+)',line)
        if not m or (m[1],m[2],m[3]) in seen:continue
        seen.add((m[1],m[2],m[3]))
        process=m[4];cause,last,methods=witness(process)
        emit(m[2],device_epoch=m[1],pid=int(m[3]),process=scope(process),reason=cause,last_anr=last,main_thread=methods)
    time.sleep(1.25)
