import re,subprocess,time
from labui import PACKAGE,adb,accessibility,label,tree,locate,launch,tap
def attach():
    root=tree()
    return [n for n in root.iter('node') if n.get('package')==PACKAGE]
def click(n):
    if accessibility(n,'click'):return
    try:tap(n)
    except subprocess.TimeoutExpired:pass
def candidate(pattern,timeout=20):
    deadline=time.monotonic()+timeout;rx=re.compile(pattern,re.I)
    while time.monotonic()<deadline:
        try:
            ns=attach()
            matches=[n for n in ns if rx.search(label(n)) and n.get('enabled')=='true']
            if matches:
                return next((n for n in matches if n.get('clickable')=='true'),matches[0])
        except (ValueError,subprocess.SubprocessError,OSError):pass
        time.sleep(.2)
    raise TimeoutError('fixture control unavailable '+pattern)
def curated_state():
    # Only individual words from this synthetic test vocabulary can leave the runner.
    known=r'LABLIVE|LABMOVIE|LABGROUP|LABSERIES|LABEP[12]|LABNOW|LABREPLAY|LABNEXT|Movies|Films|Series|Search|Watch|Regarder|Resume|Reprendre|Replay|Select|Stop|REC|Now|Today|Next'
    return [[re.findall(known,label(n),re.I),n.get('bounds'),n.get('clickable'),n.get('long-clickable'),n.get('class')] for n in attach()
      if label(n) and re.search(known,label(n),re.I) or n.get('clickable')=='true'][:85]
def button(pattern,timeout=10):click(candidate(pattern,timeout))
def focus_channel():
    from labui import clear_playback_intros
    for pattern in (r'(?im)^Lab00000A$',r'(?im)^Lab00002A$',r'(?im)^Lab00004A$'):
        try:click(candidate(pattern,8));clear_playback_intros(2);return
        except TimeoutError:pass
    raise TimeoutError('no known fixture channel in the foreground catalogue')
