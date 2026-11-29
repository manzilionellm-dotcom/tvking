"""Collect a same-PID ART trace when Android classifies an input stall as an app ANR."""
import datetime
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from art_symbols import android, classify, package, stacks

def fields(line):
    # Retain Android's event type, queue and durations without free-form input names/contents.
    record={}
    for key,pattern in {
        'reason':r'(Input dispatching timed out|no focused window|Broadcast of Intent|executing service|ContentProvider|not responding)',
        'wait_ms':r'Waited (\d+)ms',
        'event':r'Waited \d+ms for (FocusEvent|MotionEvent|KeyEvent|TouchModeEvent|DragEvent|CaptureEvent|SensorEvent)',
        'has_focus':r'hasFocus=(true|false)', 'action':r'action=(ACTION_[A-Z_]+|DOWN|UP|MOVE)',
        'wait_queue':r'WaitQueue:\s*length=(\d+)', 'outbound_queue':r'OutboundQueue:\s*length=(\d+)',
        'age_ms':r'(?:age|oldestEntryAge)=(\d+(?:\.\d+)?)\s*ms',
        'event_count':r'\((\d+) entries?\)',
    }.items():
        m=re.search(pattern,line,re.I)
        if m:record[key]=m[1]
    return record

def current_pressure(pid):
    mem=android('cat','/proc/meminfo')
    proc=android('cat','/proc/'+pid+'/status')
    focus=android('dumpsys','window','displays')
    current=next((line for line in focus.splitlines() if 'mCurrentFocus=' in line), '')
    fg=re.search(r'\bu\d+ ([a-z][\w.]+)/',current)
    pressure={'mem_kib':{k:int(v) for k,v in re.findall(r'^(MemAvailable|MemFree|MemTotal|SwapFree|SwapTotal):\s+(\d+)',mem,re.M)},
              'process_kib':{k:int(v) for k,v in re.findall(r'^(VmRSS|VmSwap|VmSize):\s+(\d+)',proc,re.M)},
              'process_threads':re.findall(r'^Threads:\s*(\d+)',proc,re.M)[:1],
              'visible_focus_package':fg[1] if fg and (fg[1]==package or fg[1].startswith(('com.android.','com.google.android.apps.nexuslauncher'))) else None}
    for key in ('cpu','memory','io'):
        psi=android('cat','/proc/pressure/'+key)
        pressure[key+'_pressure']=[line for line in psi.splitlines() if re.fullmatch(r'(some|full) avg10=[0-9.]+ avg60=[0-9.]+ avg300=[0-9.]+ total=[0-9]+',line)]
    cpu=android('dumpsys','cpuinfo')
    for line in cpu.splitlines():
        if package in line:
            perc=re.search(r'([0-9.]+)%\s+\d+/'+re.escape(package)+r':\s*([0-9.]+)% user \+ ([0-9.]+)% kernel',line)
            if perc:pressure['package_cpu_percent']={'total':perc[1],'user':perc[2],'kernel':perc[3]}
        if '% TOTAL:' in line:
            pressure['system_cpu_percent']=dict((label,val) for val,label in re.findall(r'([0-9.]+)% (user|kernel|iowait|irq|softirq)',line))
    load=android('cat','/proc/loadavg').split()[:3]
    pressure['load_average']=[float(x) for x in load if re.fullmatch(r'[0-9.]+',x)]
    return pressure

def connection_dump():
    lines=android('dumpsys','input',timeout=12).splitlines()
    results=[]
    last=None
    for ln in lines:
        if 'Connection ' in ln and ('channel=' in ln or 'status=' in ln):
            last=None
            if package in ln:
                last={'queues':[]}
                m=re.search(r'status=(\w+)',ln);last['status']=m[1] if m else None
                results.append(last)
        elif last is not None:
            if 'Connection ' in ln or (ln.strip() and not ln.startswith('      ')):
                last=None
                continue
            f=fields(ln)
            if f and len(last['queues'])<10:last['queues'].append(f)
    return results[:5]

def write(p,data):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,indent=2)+'\n');tmp.replace(p)

class Watch:
    def __init__(self,location,identity):
        self.file=Path(location)/'first-package-anr.json'
        self.identity=identity
        self.started=threading.Event();self.done=threading.Event()
        self.anchor=android('date','+%s.%3N').strip()
        if not re.fullmatch(r'\d+\.\d{3}',self.anchor):raise ValueError('No Android event-clock anchor')
        self.log=subprocess.Popen(['adb','logcat','-b','events','-T',self.anchor,'-v','epoch','am_anr:I','*:S'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        self.runner=threading.Thread(target=self.listen,daemon=True);self.runner.start()

    def listen(self):
        for line in self.log.stdout:
            m=re.search(r'am_anr\s*:\s*\[\s*\d+\s*,\s*(\d+)\s*,\s*'+re.escape(package)+r'\s*,',line)
            if not m:continue
            pid=m[1]
            when=re.match(r'\s*(\d+\.\d+)',line)
            if not when or float(when[1])<float(self.anchor):continue
            record={'utc_collector':datetime.datetime.now(datetime.timezone.utc).isoformat(),'package':package,'event_pid':int(pid),
                    'android_epoch_s':when[1] if when else None,'android_event':fields(line),
                    'matched_verified_install_sha':self.identity['sha256'],'installed_version_code':self.identity['versionCode']}
            self.started.set()
            try:
                write(self.file,record)
                def pressure_worker():
                    record['pressure']=current_pressure(pid)
                    record['input_connections_after_event']=connection_dump()
                diagnostic=threading.Thread(target=pressure_worker,daemon=True);diagnostic.start()
                deadline=time.monotonic()+80
                while time.monotonic()<deadline:
                    for filename in android('ls','-t','/data/anr').splitlines()[:5]:
                        if not re.fullmatch(r'anr_[\w.-]+|traces\.txt',filename):continue
                        dump=android('cat','/data/anr/'+filename,timeout=20)
                        trace=stacks(dump)
                        if not trace or trace['trace_pid']!=int(pid) or not trace['threads']:continue
                        record['same_pid_art_trace']=trace
                        record['anr_subject']=next((fields(l) for l in dump.splitlines()[:12] if l.startswith('Subject:')), {})
                        if any(t['name']=='main' and t['top_frames'] for t in trace['threads']):break
                    if record.get('same_pid_art_trace'):break
                    time.sleep(.6)
                diagnostic.join(55)
                start=str(max(0,int(float(record['android_epoch_s'] or time.time()))-10))
                logs=android('logcat','-d','-b','system','-b','main','-T',start+'.000','-v','epoch','InputDispatcher:V','ActivityManager:I','*:S')
                record['inputdispatcher']=[{'epoch':ln.split()[0],**fields(ln)} for ln in logs.splitlines() if package in ln and fields(ln)][:15]
                record['same_pid_current_cmdline']=android('cat','/proc/'+pid+'/cmdline').split('\x00')[0]==package
                record['capture_complete']=True
            finally:
                write(self.file,record); self.done.set()
            return

    def finish(self):
        if self.started.is_set():self.done.wait(150)
        self.log.terminate()
        try:self.log.wait(timeout=4)
        except subprocess.TimeoutExpired:self.log.kill()
