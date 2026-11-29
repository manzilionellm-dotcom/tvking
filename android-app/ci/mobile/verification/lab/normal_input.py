import re,time,subprocess
from xml.etree import ElementTree as ET
from labui import adb,tree,tap,PACKAGE
from catalog_view import bounds
def known(row):
    return (row.get('text') or row.get('content-desc') or '').strip()
def observed():
    for _ in range(3):
        try:return tree()
        except (ET.ParseError, OSError, subprocess.SubprocessError):time.sleep(.16)
    raise TimeoutError('Android hierarchy unavailable')
def find(root,pattern):
    for n in root.iter('node'):
        if n.get('package')!=PACKAGE:continue
        labels=(n.get('text','')+'\n'+n.get('content-desc','')).splitlines()
        if any(re.search(pattern,v.strip(),re.I) for v in labels):return n
    return None
def recover_system_ui():
    root=observed()
    rows=list(root.iter('node'))
    if not any(n.get('package')=='android' and re.search(r"^(?:System UI|Process system) isn.t responding$",known(n),re.I) for n in rows):return False
    wait=next((n for n in rows if n.get('package')=='android' and (known(n).strip().lower()=='wait' or n.get('resource-id','').endswith('/aerr_wait'))),None)
    if wait is None:return False
    tap(wait);time.sleep(.85)
    return True
def wait_result(fn,seconds=18):
    stop=time.monotonic()+seconds
    while time.monotonic()<stop:
        r=observed();v=fn(r)
        if v is not None:return v
        if any(n.get('package')=='android' and re.search(r"^(?:System UI|Process system) isn.t responding$",known(n),re.I) for n in r.iter('node')):
            recover_system_ui()
        time.sleep(.22)
    raise TimeoutError('Expected normal source UI state missing')
def edit_rows(r):
    return sorted((n for n in r.iter('node') if n.get('package')==PACKAGE and n.get('class')=='android.widget.EditText' and n.get('enabled')=='true' and bounds(n)[2]>bounds(n)[0]),key=lambda n:bounds(n)[1])
def field_for(root,label):
    title=find(root,label);rows=edit_rows(root)
    if title is None:return None
    below=[n for n in rows if bounds(n)[1]>=bounds(title)[1]-2 and abs(bounds(n)[1]-bounds(title)[3])<65]
    return below[0] if below else None
def labelled_field(root,title):
    node=field_for(root,title)
    if node is not None:return node
    label=find(root,title)
    if label is None:return None
    left,top,right,bottom=bounds(label)
    if right-left<60:return None
    upcoming=[bounds(n)[1] for n in root.iter('node') if n.get('package')==PACKAGE and
              known(n) and bounds(n)[1]>bottom+20 and bounds(n)[0]<right and bounds(n)[2]>left]
    if not upcoming:return None
    next_label=min(upcoming)
    if next_label-bottom<38:return None
    center=bottom+min(55,(next_label-bottom)//2)
    # Location inferred from the drawn label and the control below it. The
    # supplier only accepts the nonce unique to this individual UI attempt.
    return ET.Element('node',bounds=f'[{left+8},{center-3}][{right-8},{center+3}]',inferred='true')

def sheet(root):
    return find(root,r'^My own source$|^Ma source perso(?:nnelle)?$') is not None and find(root,r'Load my channels|Charger mes cha') is not None

def choose_mode(root,mode):
    node=find(root,r'^Xtream$' if mode=='xtream' else r'^M3U$')
    if node is not None:tap(node);return True
    label=find(root,r'^M3U URL$|^URL M3U$|^Xtream server$|^Serveur Xtream$')
    if label is None:return False
    y=bounds(label)[1];pairs=[]
    for n in root.iter('node'):
        l,t,r,b=bounds(n)
        if n.get('package')==PACKAGE and not known(n) and 40<=b-t<=120 and 0<=y-b<100 and r-l>120:
            pairs.append((l,t,r,b,n))
    for a in sorted(pairs,key=lambda row:row[0]):
        for b in pairs:
            if a[2]<=b[0] and abs(a[1]-b[1])<4 and abs(a[3]-b[3])<4 and abs((a[2]-a[0])-(b[2]-b[0]))<12:
                tap((b if mode=='xtream' else a)[-1]);return True
    return False

def open_form(mode):
    route=r'^Xtream Codes$|^Codes Xtream$' if mode=='xtream' else r'^Add an M3U list$|^Ajouter une liste M3U$'
    title=r'^Xtream server$|^Serveur Xtream$' if mode=='xtream' else r'^M3U URL$|^URL M3U$'
    from labui import accessibility
    # A stale home tree can arrive while the bottom sheet is animating. After
    # a tap keep watching both destinations, including during any retry.
    next_attempt=0.0;attempts=0
    deadline=time.monotonic()+62
    while time.monotonic()<deadline:
        try:r=observed()
        except TimeoutError:continue
        if find(r,title) is not None and (edit_rows(r) or labelled_field(r,title) is not None):return
        if sheet(r):
            if find(r,title) is not None:return
            if time.monotonic()>=next_attempt and choose_mode(r,mode):next_attempt=time.monotonic()+8
            time.sleep(.25);continue
        if find(r,title) is not None:
            time.sleep(.22);continue
        visible=find(r,route)
        if visible is None:visible=find(r,r'^My own source$|^Ma source perso(?:nnelle)?$')
        if visible is not None and time.monotonic()>=next_attempt and attempts<3:
            if attempts==0 or not accessibility(visible,'click'):tap(visible)
            attempts+=1;next_attempt=time.monotonic()+11
        elif any(n.get('package')=='android' and 'responding' in known(n) for n in r.iter('node')):
            recover_system_ui()
        time.sleep(.22)
    raise TimeoutError('Selected personal input field missing')
def hide_ime():
    res=adb('shell','dumpsys','input_method',timeout=16)
    return bool(re.search(r'\bm(?:Is)?Input(?:View)?Shown=true|\bisInputViewShown=true',res,re.I))
def fixture_paste(value):
    import json,socket
    request=(json.dumps(dict(op='fixture-clipboard',content=value))+'\n').encode()
    with socket.create_connection(('127.0.0.1',18431),6) as client:
        client.sendall(request)
        if client.recv(4)!=b'OK':
            raise RuntimeError('Synthetic clipboard did not acknowledge the test value')
    adb('shell','input','keyevent','KEYCODE_PASTE')

def focused_edit(root):
    return next((n for n in edit_rows(root) if n.get('focused')=='true'),None)

def enter_actual(mode,values):
    from labui import accessibility
    labels=([r'^M3U URL$|^URL M3U$'] if mode=='m3u' else
            [r'^Xtream server$|^Serveur Xtream$',r'^Username$|^Utilisateur$',r'^Password$|^Mot de passe$'])
    verified=[]
    for index,(label,value) in enumerate(zip(labels,values)):
        node=wait_result(lambda r:labelled_field(r,label),22)
        tap(node)
        # Re-read the real Android field after the keyboard has moved the sheet.
        time.sleep(.85)
        try:
            focused=wait_result(lambda r:focused_edit(r),5)
        except TimeoutError:
            focused=None
        accepted=False
        if focused is not None:
            accepted=accessibility(focused,'set',value)
        def entered(root):
            n=focused_edit(root)
            if n is None:return None
            text=n.get('text') or n.get('content-desc') or ''
            if text==value or (n.get('password')=='true' and len(text)==len(value)):
                return True
            return None
        try:
            ok=bool(wait_result(entered,2)) if accepted else False
        except (TimeoutError,subprocess.SubprocessError):
            ok=False
        if not ok:
            # Replace the contents when a masked or merged Flutter node hid them.
            if focused is not None:
                accessibility(focused,'set','')
            fixture_paste(value)
            time.sleep(.55)
            try:ok=bool(wait_result(entered,2))
            except (TimeoutError,subprocess.SubprocessError):ok=False
        verified.append(ok)
        # Expose the next labelled field or submit without dismissing the sheet.
        if hide_ime():
            adb('shell','input','keyevent','KEYCODE_BACK')
            time.sleep(.7)
    return verified
