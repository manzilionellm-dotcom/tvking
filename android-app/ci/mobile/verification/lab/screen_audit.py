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
            if good or n.get("clickable")=="true" or (n.get("class") or "").endswith("EditText"):
                found.append(dict(text=good,bounds=n.get("bounds"),type=n.get("class"),app=n.get("package")==PACKAGE))
        return found[:90]
    except Exception:
        return []
