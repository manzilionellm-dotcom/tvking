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
    return next((n for n in root.iter('node') if n.get('package')==PACKAGE and n.get('enabled')=='true' and re.search(pattern,known(n),re.I)),None)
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
        if field_for(r,title) is not None:return
        if find(r,title) is not None:
            time.sleep(.22);continue
        visible=find(r,route)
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
def enter_actual(mode,values):
    labels=([r'^M3U URL$|^URL M3U$'] if mode=='m3u' else [r'^Xtream server$|^Serveur Xtream$',r'^Username$|^Utilisateur$',r'^Password$|^Mot de passe$'])
    verified=[]
    for label,value in zip(labels,values):
        node=wait_result(lambda r:field_for(r,label),15)
        tap(node)
        try:wait_result(lambda r:next((n for n in edit_rows(r) if n.get('focused')=='true'),None),4)
        except TimeoutError:pass
        # Only pre-authorised loopback fixture values are admitted to shell input.
        if not re.fullmatch(r'[A-Za-z0-9:/?.=-]+',value):raise ValueError('unsupported fixture characters')
        adb('shell','input','text',value)
        def entered(r):
            for n in edit_rows(r):
                if n.get('password')=='true' and n.get('focused')=='true' and len(n.get('text',''))==len(value):return True
                if n.get('text')==value or n.get('content-desc')==value:return True
            return None
        try:wait_result(entered,7)
        except TimeoutError:
            # The platform can move the field during keyboard animation. Use the
            # visible native edit action as a second input path, then verify it.
            from labui import accessibility
            retry=wait_result(lambda r:field_for(r,label),10)
            if not accessibility(retry,'set',value):raise
            try:wait_result(entered,7)
            except TimeoutError:
                hints=[(n.get('focused'),n.get('password'),len(n.get('text','')),len(n.get('content-desc',''))) for n in edit_rows(observed())]
                raise RuntimeError('Fixture input was not retained by the edit control '+str(hints))
        verified.append(True)
        if hide_ime():
            adb('shell','input','keyevent','KEYCODE_BACK')
            time.sleep(.35)
    return verified
