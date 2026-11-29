"""Read the coordinates that Android input uses, independently of the display image returned by the host."""
import re
from labui import adb


def geometry():
    text=adb("shell","dumpsys","input",timeout=9)
    viewport=next((line for line in text.splitlines() if "Viewport" in line and
                   ("displayId=0" in line or "displayId= 0" in line) and "logicalFrame" in line),"")
    pair=r"\[\s*0\s*,\s*0\s*,\s*(\d+)\s*,\s*(\d+)\s*\]"
    q=re.search(r"logicalFrame="+pair,viewport)
    p=re.search(r"physicalFrame="+pair,viewport)
    rot=re.search(r"orientation\s*=\s*(\d+)",viewport)
    source="InputReader display 0 logicalFrame"
    if q is None:
        q=re.search(r"\bcur=(\d+)x(\d+)\b",adb("shell","dumpsys","window","displays",timeout=8))
        source="WindowManager display 0 cur"
    wm=adb("shell","wm","size",timeout=7)
    sizes=[tuple(map(int,x)) for x in re.findall(r"(\d+)x(\d+)",wm)]
    if q is None:
        if not sizes:raise RuntimeError("logical input frame unavailable")
        w,h=sizes[-1]
        orientation=adb("shell","settings","get","system","user_rotation",timeout=6)
        if orientation in ('1','3'):w,h=h,w
        source="wm effective size plus user rotation"
    else:w,h=map(int,q.groups())
    return dict(logical=[w,h],physical_frame=list(map(int,p.groups())) if p else (sizes[0] if sizes else None),
                reported_sizes=sizes,orientation=int(rot[1]) if rot else None,evidence=source)
