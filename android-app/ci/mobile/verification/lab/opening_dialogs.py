"""Only two known OS wait dialogues and the visible local playback permission."""
import json,re,socket,subprocess,threading,time
from xml.etree import ElementTree as ET

def compact(node):
    return ' '.join((node.get('text') or node.get('content-desc') or '').split()).replace('’',"'").casefold()

def resolve(root,package):
    nodes=list(root.iter('node'))
    system=[n for n in nodes if n.get('package') in ('android','com.android.systemui')]
    if any(compact(n) in {"process system isn't responding","system ui isn't responding"} for n in system):
        ok=next((n for n in system if compact(n)=='wait'),None)
        if ok is not None:return ('android-system-wait',ok)
    if any('viewing full screen' in compact(n) for n in system):
        ok=next((n for n in system if compact(n)=='got it'),None)
        if ok is not None:return ('android-full-screen-education',ok)
    owned=[n for n in nodes if n.get('package')==package]
    title=any(compact(n) in ('cellular data','données mobiles') for n in owned)
    if title:
        ok=next((n for n in owned if compact(n) in ('continue','continuer','play anyway')),None)
        if ok is not None:return ('allow-local-playback-on-cellular',ok)
    return None

def snapshot():
    with socket.create_connection(('127.0.0.1',18431),1) as s:
        s.settimeout(7)
        s.sendall(b'SNAPSHOT\n')
        with s.makefile('rb') as r:return ET.parse(r).getroot()

def click(node):
    l,t,r,b=map(int,re.findall(r'-?\d+',node.get('bounds','')))
    if r<=l or b<=t:return False
    x,y=(l+r)//2,(t+b)//2
    data=dict(op='click',pkg=node.get('package'),widget=node.get('class'),x=x,y=y,label=node.get('text') or node.get('content-desc') or '',content='')
    try:
        with socket.create_connection(('127.0.0.1',18431),1) as s:
            s.settimeout(2);s.sendall((json.dumps(data)+'\n').encode())
            if s.recv(4)==b'OK':return True
    except OSError:pass
    p=subprocess.run(['adb','shell','input','tap',str(x),str(y)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3)
    return p.returncode==0

class OpeningDialogs:
    def __init__(self,package,emit):
        self.package,self.emit=package,emit;self.stop=threading.Event();self.events=[]
    def __enter__(self):
        self.started=time.monotonic();self.socket_failures=0;self.scans=0;self.lock=threading.Lock()
        self.thread=threading.Thread(target=self._watch,daemon=True);self.thread.start()
        return self
    def _watch(self):
        last={}
        while not self.stop.is_set():
            try:
                result=resolve(snapshot(),self.package);self.scans+=1
                if result and time.monotonic()-last.get(result[0],0)>=2 and not self.stop.is_set():
                    kind,node=result;last[kind]=time.monotonic()
                    self.events.append(dict(kind=kind,opening_elapsed_ms=round((last[kind]-self.started)*1000),accepted=click(node)))
            except (OSError,ValueError,ET.ParseError,subprocess.SubprocessError):self.socket_failures+=1
            self.stop.wait(.9)
    def foreground(self):
        from labui import tree
        try:
            root=tree();action=resolve(root,self.package)
            if action:
                kind,node=action
                ok=click(node)
                self.events.append(dict(kind=kind,opening_elapsed_ms=round((time.monotonic()-self.started)*1000),accepted=ok,source='foreground-hierarchy'))
                return ok
        except (OSError,ValueError,TimeoutError,ET.ParseError,subprocess.SubprocessError):pass
        return False
    def wait(self,seconds):
        start=len(self.events)
        self.stop.wait(seconds)
        return [e['kind'] for e in self.events[start:] if e['accepted']]
    def __exit__(self,*ignored):
        self.stop.set();self.thread.join(4)
        self.emit('opening-dialog-actions',events=list(self.events),completed_scans=self.scans,observer_errors=self.socket_failures)
