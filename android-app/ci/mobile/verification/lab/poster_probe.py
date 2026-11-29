"""Identify authored VOD cover pixels and rendered user action words, on a controlled emulator."""
from xml.etree.ElementTree import Element
from PIL import Image,ImageDraw,ImageOps
import io,re,subprocess
from labui import PACKAGE

COLORS={'M':(245,18,175),'G':(38,230,67),'C':(12,218,239)}
BANDS={'movie':'MGC','series':'CMG'}
def cover(kind):
    image=Image.new('RGB',(200,300),'black');draw=ImageDraw.Draw(image)
    for i,c in enumerate(BANDS[kind]):
        draw.rectangle((i*66,15,(i+1)*66-1,260),fill=COLORS[c])
    draw.text((12,273),'7 MOTION LAB '+kind.upper(),fill='white')
    buf=io.BytesIO();image.save(buf,'PNG');return buf.getvalue()
def screen():return Image.open(io.BytesIO(subprocess.check_output(['adb','exec-out','screencap','-p'],timeout=10))).convert('RGB')
def node(x,y,text):
    return Element('node',{'bounds':f'[{x-2},{y-2}][{x+2},{y+2}]','text':text,'content-desc':'','package':PACKAGE,'class':'android.widget.Button','ocr':'true'})
def poster(image,kind):
    w,h=image.size;small=image.resize((270,round(h*270/w)));sw,sh=small.size;pix=small.load()
    def classify(rgb):
        return next((n for n,col in COLORS.items() if sum(abs(rgb[i]-col[i])for i in range(3))<85),None)
    for y in range(int(sh*.22),int(sh*.85),3):
        runs=[];prev=None;start=0
        for x in range(sw+1):
            seen=classify(pix[x,y]) if x<sw else None
            if seen!=prev:
                if prev and x-start>=4:runs.append((prev,start,x-1))
                prev=seen;start=x
        for a,b,c in zip(runs,runs[1:],runs[2:]):
            if a[0]+b[0]+c[0]==BANDS[kind] and b[1]-a[2]<5 and c[1]-b[2]<5 and c[2]-a[1]>=17:
                return node(round((b[1]+b[2])*.5*w/sw),round(y*h/sh),kind+' fixture poster')
    return None
def words(image,pattern):
    known=('Movies','Films','Search','Watch','Play','Resume','TV Series','Replay','LABEP1','LABEP2','LABSERIES','My account','TV Guide','LABREPLAY')
    possible={x.casefold()for x in known if re.search(pattern,x,re.I)}
    if not possible:return None
    data=io.BytesIO();ImageOps.autocontrast(ImageOps.grayscale(image)).save(data,format='PNG')
    try:tsv=subprocess.run(['tesseract','stdin','stdout','--psm','11','tsv'],input=data.getvalue(),capture_output=True,timeout=5).stdout.decode(errors='replace')
    except (OSError,subprocess.SubprocessError):return None
    lines={}
    for row in tsv.splitlines():
        q=row.split('\t')
        if len(q)==12 and q[0]=='5' and q[-1].strip():
            lines.setdefault(tuple(q[1:5]),[]).append((q[-1].strip(),*map(int,q[6:10])))
    for items in lines.values():
        for n in range(1,min(len(items),2)+1):
            for i in range(len(items)-n+1):
                group=items[i:i+n];caption=' '.join(k[0]for k in group)
                if caption.casefold() in possible:
                    x1=min(k[1]for k in group);y1=min(k[2]for k in group);x2=max(k[1]+k[3]for k in group);y2=max(k[2]+k[4]for k in group)
                    return node((x1+x2)//2,(y1+y2)//2,caption)
    return None
