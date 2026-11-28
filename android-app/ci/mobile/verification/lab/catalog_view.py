"""Identify the app's bottom navigation and vertical list without driving Android."""
import re

CHANNEL = re.compile(r'\bLAB\d{5}[AB]\b', re.I)
TABS = re.compile(r'^(home|accueil|favorites|favoris|sport|search|rechercher)$',re.I)

def bounds(node):
    values=re.findall(r'-?\d+', node.get('bounds',''))
    return tuple(map(int,values)) if len(values)==4 else (0,0,0,0)

def caption(node):
    return ' '.join(dict.fromkeys(v for v in (node.get('text'),node.get('content-desc')) if v)).strip()

def dock_top(root,package):
    nodes=list(root.iter('node'))
    height=max((bounds(n)[3] for n in nodes),default=0)
    tabs=[]
    for n in nodes:
        l,t,r,b=bounds(n)
        if n.get('package')==package and TABS.fullmatch(caption(n)) and t>height*.5 and l<r and t<b:
            tabs.append((l,t,r,b,caption(n).lower()))
    # A top action named Sport and the solitary Favorites shortcut are not the dock.
    for l,t,r,b,name in tabs:
        if any(other!=name and abs(u-t)<8 and abs(v-b)<8 and (x>=r-3 or y<=l+3)
               for x,u,y,v,other in tabs):
            return t
    return None

def vertical_rows(rows):
    """Two distinct items occupying non-overlapping vertical bands."""
    return any(a!=b and (first[3]<=second[1]+3 or second[3]<=first[1]+3)
               for a,first in rows for b,second in rows)

def category_header(root,package,group):
    nodes=list(root.iter('node'))
    height=max((bounds(n)[3] for n in nodes),default=0)
    return any(n.get('package')==package and bounds(n)[1]<height*.55 and
               re.fullmatch(group+r'(?:\s+\d+)?',caption(n),re.I) for n in nodes)

def channel_visible(root,package,needle,group=r'LABGROUP\d{3}'):
    if not category_header(root,package,group):return None
    limit=dock_top(root,package)
    candidates=[]
    for n in root.iter('node'):
        if n.get('package')!=package or n.get('enabled')!='true': continue
        matches=CHANNEL.findall(caption(n))
        l,t,r,b=bounds(n)
        if limit is not None: b=min(b,limit-8)
        if len(matches)==1 and l<r and b>t+8:
            candidates.append((matches[0].upper(),(l,t,r,b),n))
    if not vertical_rows([(key,box) for key,box,n in candidates]):return None
    return next((n for key,box,n in candidates if re.search(needle,key,re.I)),None)
