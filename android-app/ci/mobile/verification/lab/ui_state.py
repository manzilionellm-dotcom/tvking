import re,subprocess,time,os,json
from pathlib import Path
from xml.etree import ElementTree as ET
from labui import PACKAGE,adb,accessibility,label,tree,locate,launch,tap
_last_wait=0
def attach():
    global _last_wait
    try:root=tree()
    except (ET.ParseError,OSError,subprocess.SubprocessError):return []
    nodes=list(root.iter('node'))
    android=[n for n in nodes if n.get('package')=='android']
    wait=next((n for n in android if re.fullmatch(r'Wait|Attendre',label(n),re.I)),None)
    close=any(re.fullmatch(r'Close app|Fermer l.application',label(n),re.I) for n in android)
    if wait is not None and close and time.monotonic()-_last_wait>45:
        text=' '.join(label(n).lower() for n in android)
        name=next((v for v in ("7 motion","system ui","launcher","google play services") if v in text),None)
        file=Path(os.environ['GITHUB_WORKSPACE'])/'results'/'anr-dialog.jsonl'
        with file.open('a') as out:out.write(json.dumps(dict(stage='system-dialog',process_label=name,action='Wait',t=time.monotonic()))+'\n')
        _last_wait=time.monotonic();tap(wait);time.sleep(.6);return []
    return [n for n in nodes if n.get('package')==PACKAGE]
def click(n):
    if n.get('ocr')=='true':tap(n);return
    if accessibility(n,'click'):return
    try:tap(n)
    except subprocess.TimeoutExpired:pass
def candidate(pattern,timeout=20):
    deadline=time.monotonic()+timeout;rx=re.compile(pattern,re.I);next_ocr=time.monotonic()+1.0
    while time.monotonic()<deadline:
        try:
            ns=attach()
            matches=[n for n in ns if rx.search(label(n)) and n.get('enabled')=='true']
            if matches:
                return next((n for n in matches if n.get('clickable')=='true'),matches[0])
        except (ValueError,subprocess.SubprocessError,OSError):pass
        if time.monotonic()>=next_ocr:
            try:
                from poster_probe import screen,words
                found=words(screen(),pattern)
                if found is not None:return found
            except (OSError,subprocess.SubprocessError):pass
            next_ocr=time.monotonic()+2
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

def wait_for_schema(db):
    if not db.startswith('/data/user/0/com.manzilionellm.tvking.lab/'):
        raise ValueError('LAB schema only')
    deadline=time.monotonic()+75
    while time.monotonic()<deadline:
        result=subprocess.run(['adb','shell','/data/local/tmp/seven-catalog-read',db],
                              capture_output=True,text=True,timeout=8)
        if result.returncode==0 and re.fullmatch(r'\d+,\d+',result.stdout.strip()):
            time.sleep(.8)
            return
        time.sleep(.4)
    raise TimeoutError('catalogue schema not ready')
