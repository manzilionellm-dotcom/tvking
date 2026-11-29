"""Locate only the controlled channel or its category on the rendered Android display."""
import csv
import io
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from PIL import Image
from labui import adb, PACKAGE

def captured():
    png=subprocess.check_output(['adb','exec-out','screencap','-p'],timeout=12)
    img=Image.open(io.BytesIO(png));w,h=img.size
    result=subprocess.run(['tesseract','stdin','stdout','--psm','11','tsv'],input=png,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=12,check=True)
    rows=[]
    for word in csv.DictReader(io.StringIO(result.stdout.decode()),delimiter='\t'):
        value=re.sub('[^A-Z0-9]','',word['text'].upper()).replace('O','0')
        if not value:continue
        x,y,ww,hh=[int(word[f]) for f in ('left','top','width','height')]
        rows.append((value,(x,y,x+ww,y+hh)))
    joined=[]
    for i,(left,area) in enumerate(rows):
        text=left;ln,top,right,bottom=area
        for token,box in rows[i+1:i+3]:
            if abs(box[1]-top)>max(7,(bottom-top)//2) or not -5<=box[0]-right<=max(22,(bottom-top)*2):break
            text+=token;right=box[2];bottom=max(bottom,box[3]);joined.append((text,(ln,top,right,bottom)))
    return (w,h),rows+joined

def fixture_control(text,box):
    l,t,r,b=box
    return ET.Element('node',{'text':text,'content-desc':text,'bounds':f'[{l},{t}][{r},{b}]',
        'package':PACKAGE,'enabled':'true','clickable':'true','class':'android.widget.Button'})

def pick(emit):
    for step in range(13):
        active=adb('shell','dumpsys','activity','activities',timeout=10)
        focuses=[m[1] for m in re.finditer(r'(?:topResumedActivity|mResumedActivity)[=:]([^\n]+)',active)]
        if not any(re.search(r'(?<![a-zA-Z0-9.])'+re.escape(PACKAGE)+'/',line) for line in focuses):
            raise TimeoutError('The controlled app is not in front of the rendered display')
        (w,h),rows=captured()
        words_seen=[t for t,_ in rows]
        allowed={'SUPP0RT','M0VIES','RADI0','FAV0RITES','H0ME','LIVE','CHANNElS'.upper(),'TV',
                 'LABGR0UP000','LAB00000A','LAB00001B'}
        emit('rendered-fixture-navigation',step=step,known_labels=[s for s in words_seen if s in allowed])
        for text,safe in [('LAB00000A','LAB00000A'),('LABGR0UP000','LABGROUP000')]:
            hits=[b for s,b in rows if s==text and b[1]>h*.035 and b[3]<h*.83 and b[2]>b[0]+12]
            if not hits:continue
            box=sorted(hits,key=lambda x:x[1])[0]
            if text=='LAB00000A':
                # The native touch is issued later; its first video frame must still be read optically.
                return fixture_control(safe,box)
            adb('shell','input','tap',str((box[0]+box[2])//2),str((box[1]+box[3])//2))
            time.sleep(.65);break
        else:
            if not any(t in allowed for t in words_seen):time.sleep(.35);continue
            ratio=(.70,.34) if step<9 else (.35,.73)
            adb('shell','input','swipe',str(round(w*.48)),str(round(h*ratio[0])),
                str(round(w*.48)),str(round(h*ratio[1])),'380')
            time.sleep(.45)
    raise TimeoutError('Visible controlled channel text was not recovered from the display')
