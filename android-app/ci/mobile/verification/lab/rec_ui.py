"""Read REC and STOP while the signed app's four-second controls are displayed."""
import io,re,subprocess,time
from xml.etree.ElementTree import Element
from PIL import Image,ImageOps
from labui import PACKAGE,adb

def screen():
    return Image.open(io.BytesIO(subprocess.check_output(['adb','exec-out','screencap','-p'],timeout=7))).convert('RGB')

def locate_word(image,stop):
    w,h=image.size
    # Stop is offered both in the same bottom action row and in a top recording badge.
    crop_y=int(h*.61)
    area=ImageOps.grayscale(image.crop((0,crop_y,w,h)))
    area=ImageOps.autocontrast(area)
    scale=2 if w<950 else 1
    if scale!=1:area=area.resize((area.width*scale,area.height*scale))
    data=io.BytesIO();area.save(data,format='PNG')
    try:
        p=subprocess.run(['tesseract','stdin','stdout','--psm','11','tsv'],input=data.getvalue(),
                          capture_output=True,timeout=4)
    except (OSError,subprocess.SubprocessError):return None
    for line in p.stdout.decode(errors='replace').splitlines()[1:]:
        fields=line.split('\t');word=fields[-1].strip().upper()
        if len(fields)!=12 or fields[0]!='5' or word not in (('STOP','ARRÊTER') if stop else ('REC',)):continue
        x,y,bw,bh=map(int,fields[6:10]);x//=scale;y=y//scale+crop_y;bw//=scale;bh//=scale
        if .07*w<x<.95*w and .62*h<y<.982*h:
            return Element('node',{'bounds':f'[{x},{y}][{x+bw},{y+bh}]','text':word,'content-desc':'',
                                   'package':PACKAGE,'class':'android.widget.Button','ocr':'true'})
    return None

def locate(pattern):
    stop='STOP' in pattern or 'Arrêter' in pattern
    for reopen in range(3):
        pic=screen();node=locate_word(pic,stop)
        if node is not None:return node
        w,h=pic.size
        # Reveal via the left-middle of the video, away from the central playback and bottom controls.
        adb('shell','input','tap',str(int(w*.36)),str(int(h*.42)),timeout=6)
        time.sleep(.22)
        # Capture both frames before OCR, while the controls are still visible.
        images=[screen()];time.sleep(.26);images.append(screen())
        for image in images:
            node=locate_word(image,stop)
            if node is not None:return node
    return None
