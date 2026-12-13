"""Recheck actions with physical key sequences and pictures when accessibility nodes are merged."""
import traceback
import time
import re
from smoke import HOME_ENTRY, MENU
def run(c):
    s=c.s
    d=c.data
    d['cases']={}
    def snap(tag):
        root,_=s.tree(compressed=False)
        (c.proof/(tag+'.png')).write_bytes(c.screen())
        return root
    def focus(root):
        return [s.bounds(n) for n in root.iter('node') if n.get('focused')=='true' and s.bounds(n)]
    def step(tag,fn):
        row=d['cases'][tag]=dict(passed=False)
        try:
            row['passed']=bool(fn(row))
        except Exception as x:
            row['error']=type(x).__name__
            row['lines']=[item.lineno for item in traceback.extract_tb(x.__traceback__)]
            (c.proof/(tag+'-error.png')).write_bytes(c.screen())
        c.save(tag)
    def home(r):
        r.update(i=1)
        s.select(HOME_ENTRY)
        labels=('En direct · Emotion QA Direct','Live · Emotion QA Direct')
        s.wait_labels(labels,timeout=18)
        s.select(MENU[0],activate=False)
        r['beforeFocus']=focus(snap('01-home-tile'))
        s.key('KEYCODE_DPAD_UP')
        root=snap('02-home-up')
        r['afterFocus']=focus(root)
        r['target']=[s.bounds(x) for x in s.matching(root,labels)]
        r['focused']=any(x in r['target'] for x in r['afterFocus'])
        r['counts']=c.counts()
        s.key('KEYCODE_DPAD_CENTER')
        r['back']=c.observed(r,'returned',c.ms(),0)
        return r['back'] and c.same_row(r) and r['counts']==c.counts() and r['focused']
    def search(r):
        s.launch()
        s.ready()
        s.wait_labels(('En direct',),timeout=30)
        s.select(('Séries',),activate=False)
        r['beforeFocus']=focus(snap('03-series'))
        s.key('KEYCODE_DPAD_RIGHT')
        root=snap('04-search-focus')
        r['afterFocus']=focus(root)
        s.key('KEYCODE_DPAD_CENTER')
        time.sleep(1.0)
        root=snap('05-search-open')
        fields=[n for n in root.iter('node') if n.get('class')=='android.widget.EditText']
        r['field']=bool(fields)
        if not fields: return False
        for i in range(5):
            if any(n.get('focused')=='true' for n in fields): break
            s.key('KEYCODE_DPAD_UP')
            root,_=s.tree(compressed=False)
            fields=[n for n in root.iter('node') if n.get('class')=='android.widget.EditText']
        s.adb('shell','input','text','Direct')
        time.sleep(1)
        root=snap('06-search-entered')
        r['direct']=any('Emotion QA Direct' in s.node_text(n) for n in root.iter('node'))
        r['sports']=any('Emotion QA Sports' in s.node_text(n) for n in root.iter('node'))
        return r['direct'] and not r['sports']
    step('homeFocus',home)
    step('searchByKeys',search)
    c.save('done')
    return all(r['passed'] for r in d['cases'].values())
