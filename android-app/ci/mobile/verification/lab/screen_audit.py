"""Save only known application copy and synthetic fixture labels from Android."""
import json,re
from pathlib import Path
from labui import PACKAGE,tree
PUBLIC=set(json.loads((Path(__file__).parent/"public-captions.json").read_text()))
FIXTURE=re.compile(r"(?:lab(?:group)?[0-9]+[ab]?|lab[ab]|lab film [0-9]+|Fixture (Group|Seven A|Film)|[0-9]+ channels?)",re.I)
def snapshot():
    try:
        found=[]
        for n in tree().iter("node"):
            bits=(n.get("text","")+"\n"+n.get("content-desc","")).splitlines()
            good=[v.strip() for v in bits if v.strip() in PUBLIC or FIXTURE.fullmatch(v.strip())]
            if n.get("package") in ("android","com.google.android.permissioncontroller","com.android.permissioncontroller","com.google.android.inputmethod.latin"):
                for v in bits:
                    if len(v)<180 and v not in good and not re.search(r"(?i)http|MK:|@|/[0-9A-Fa-f-]{10,}",v):
                        good.append(v)
            if good or n.get("clickable")=="true" or (n.get("class") or "").endswith("EditText"):
                found.append(dict(text=good,bounds=n.get("bounds"),type=n.get("class"),app=n.get("package")==PACKAGE,android_package=n.get("package")))
        return found[:90]
    except Exception:
        return []

def forensic_state():
    from labui import adb
    out={}
    for service,pattern in [("window",r"mCurrentFocus=Window[^\n]*? ([a-zA-Z0-9_.$]+/[a-zA-Z0-9_.$]+)"),("activity",r"(?:mResumedActivity|topResumedActivity)[^\n]*? ([a-zA-Z0-9_.$]+/[a-zA-Z0-9_.$]+)")]:
        hit=re.search(pattern,adb("shell","dumpsys",service))
        out[service]=hit[1] if hit else None
    try:out['tree_nodes']=sum(1 for _ in tree().iter('node'))
    except Exception:out['tree_nodes']=None
    return out
