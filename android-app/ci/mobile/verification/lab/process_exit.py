"""Retain only exit codes, process identity, exception classes and stack symbols for the LAB app."""
import re
import subprocess

EXCEPTION=re.compile(r'\b((?:[A-Za-z_$][\w$]*\.)+[A-Za-z_$][\w$]*(?:Exception|Error))\b')
FRAME=re.compile(r'(?:\bat\s+)((?:[\w$<>-]+\.)+[\w$<>-]+)\(([-\w.$ :?]+)\)')
METHOD=re.compile(r'\b((?:androidx\.media3\.|io\.flutter\.)[\w$.-]+)\s*\(')
SIGNAL=re.compile(r'\bsignal\s+(\d+)\s*\((SIG[A-Z]+)\)',re.I)
NATIVE=re.compile(r'#(\d+)\s+pc\s+([0-9a-fA-F]+)\s+\S*/(lib[\w.+-]+\.so)\b')

def java_symbols(text):
    classes=[];frames=[];methods=[]
    for line in text.splitlines():
        for name in EXCEPTION.findall(line):
            if name not in classes:classes.append(name)
        if (m:=FRAME.search(line)) and len(frames)<22:
            frame={'method':m[1],'location':m[2]}
            if frame not in frames:frames.append(frame)
        if FRAME.search(line):continue
        for name in METHOD.findall(line):
            if name not in methods:methods.append(name)
    return {'exception_classes':classes[:8], 'resolved_media_methods':methods[:6], 'stack_symbols':frames}

def native_symbols(text, package, pid):
    # debuggerd prints a line of stars. Split once per banner line.
    blocks=re.split(r'(?m)^.*?\*\*\* \*\*\* \*\*\*.*$',text)
    for block in reversed(blocks):
        if not re.search(r'(?:Cmdline:\s*'+re.escape(package)+r'(?:\s|$)|>>>\s*'+re.escape(package)+r'\s*<<<)',block):continue
        if pid and not re.search(r'\bpid:\s*'+re.escape(pid)+r'\b',block):continue
        sign=SIGNAL.search(block)
        return {'signal':sign[2] if sign else None,'stack':[{'frame':int(m[1]),'pc':m[2],'library':m[3]} for m in list(NATIVE.finditer(block))[:18]]}
    return None

def guest_exit(adb,package,pid):
    def read(*args):
        try:return adb(*args,timeout=6)
        except (OSError,subprocess.SubprocessError):return ''
    if not pid or not pid.isdecimal():return {'ready_pid':None,'exit_info':None,'java':None,'native':None}
    dump=read('shell','dumpsys','activity','exit-info',package)
    entries=re.split(r'ApplicationExitInfo\s*#\d+:',dump)
    matched=next((part for part in entries if re.search(r'\bpid='+re.escape(pid)+r'\b',part)),None)
    exit_info=None
    if matched:
        exit_info={}
        for key in ['reason','subreason','status','importance','pss','rss']:
            value=re.search(r'\b'+key+r'=(-?\d+(?:\s+\([A-Za-z_ -]+\))?)',matched)
            if value:exit_info[key]=value[1]
        stamp=re.search(r'\btimestamp=([0-9 :-]+(?:\.\d+)?)',matched)
        if stamp:exit_info['timestamp']=stamp[1].strip()
    java=java_symbols(read('logcat','-b','crash','-d','-t','800','--pid='+pid))
    native=native_symbols(read('logcat','-b','crash','-d','-t','1200'),package,pid)
    return {'ready_pid':pid,'exit_info':exit_info,'java':java,'native':native}
