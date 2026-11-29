"""Read the Watch caption inside the bright action button of the film detail page."""
import io
import re
import subprocess
from xml.etree.ElementTree import Element
from PIL import ImageOps

def watch_button(im):
    w,h=im.size
    if w>=h:return None
    # Locate the wide white action button on the dark movie detail template.
    # Its neighbouring Download action is dark; displayed title and height vary.
    small=im.convert('RGB').resize((180,round(h*180/w)))
    ww,hh=small.size;px=small.load()
    xs=range(int(ww*.07),int(ww*.57))
    y=round(hh*.26)
    while y<round(hh*.85):
        def white_row(line):
            return sum(min(px[x,line])>225 for x in xs)>.78*len(xs)
        if not white_row(y):
            y+=1;continue
        start=y
        end=y+1
        gap=max(2,round(.021*hh))
        while y<round(hh*.87) and y-end<gap:
            if white_row(y):end=y+1
            y+=1
        if not .035*hh<end-start<.125*hh:continue
        scale=h/hh
        top=round(start*scale);bottom=round(end*scale)
        inset=(bottom-top)//5
        area=ImageOps.grayscale(im.crop((round(.18*w),top+inset,round(.55*w),bottom-inset)))
        data=io.BytesIO();area.save(data,format='PNG')
        try:
            proc=subprocess.run(['tesseract','stdin','stdout','--psm','7'],input=data.getvalue(),capture_output=True,timeout=4,check=True)
        except (OSError,subprocess.SubprocessError):continue
        if re.search(r'\b(?:Watch|Resume|Play|Lire|Regarder|Reprendre)\b',proc.stdout.decode(errors='replace'),re.I):
            x0=round(.10*w);x1=round(.52*w)
            return Element('node',{'bounds':f'[{x0},{top}][{x1},{bottom}]','ocr':'true','text':'Watch'})
    return None

def caption(im, box, expression, psm=6):
    w,h=im.size
    x0,y0,x1,y1=[round(q*(w if i%2==0 else h)) for i,q in enumerate(box)]
    area=ImageOps.autocontrast(ImageOps.grayscale(im.crop((x0,y0,x1,y1))))
    data=io.BytesIO();area.save(data,format='PNG')
    try:
        proc=subprocess.run(['tesseract','stdin','stdout','--psm',str(psm),'tsv'],input=data.getvalue(),capture_output=True,timeout=5,check=True)
    except (OSError,subprocess.SubprocessError):return None
    for line in proc.stdout.decode(errors='replace').splitlines()[1:]:
        q=line.split('\t')
        if len(q)==12 and re.fullmatch(expression,q[-1].strip(),re.I):
            x,y,bw,bh=map(int,q[6:10])
            return Element('node',{'bounds':f'[{x+x0},{y+y0}][{x+x0+bw},{y+y0+bh}]','ocr':'true','text':q[-1]})
    return None

def permission_dialog(im):
    text=caption(im,(.01,.28,.99,.75),r'Permission')
    responding=caption(im,(.01,.28,.99,.75),r'responding[.!]?') if text is not None else None
    return caption(im,(.03,.42,.90,.61),r'Close') if responding is not None else None
