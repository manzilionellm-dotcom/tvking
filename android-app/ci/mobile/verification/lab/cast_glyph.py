"""Locate the real Cast glyph; template is restricted to a 29×24 Android fixture control."""
from PIL import Image
from poster_probe import node
TEMPLATE_ROWS=[0, 0, 134217720, 134217720, 100663324, 100663324, 100663320, 100663296, 100663296, 100663296, 100663352, 100663544, 100664288, 100665216, 100666880, 100670520, 100669560, 100677856, 100676032, 100676488, 133980956, 133980956, 0, 0]

def find(image):
    w,h=image.size;scaled=image.convert("L").resize((480,round(h*480/w)))
    width,height=scaled.size;limit=min(height,int(height*.15))
    def bits(im):
        return [sum(1<<x for x,lum in enumerate(im.crop((0,y,im.width,y+1)).getdata()) if lum>170) for y in range(im.height)]
    source=bits(scaled.crop((0,0,width,limit)))
    template=Image.new("L",(29,24));template.putdata([255*int(bool(row&(1<<x))) for row in TEMPLATE_ROWS for x in range(29)])
    strongest=(0,None)
    for factor in (.78,.88,.97,1.0,1.03,1.12,1.22):
        tw=round(29*factor);th=round(24*factor);ref=bits(template.resize((tw,th)));count=sum(k.bit_count() for k in ref);mask=(1<<tw)-1
        peak=max(range(th),key=lambda i:ref[i].bit_count())
        for y in range(2,limit-th):
            for x in range(int(width*.62),int(width*.95)-tw):
                if (ref[peak] & (source[y+peak]>>x)).bit_count()<max(2,ref[peak].bit_count()//3):continue
                crop=[(k>>x)&mask for k in source[y:y+th]]
                intersection=sum((a&b).bit_count() for a,b in zip(crop,ref))
                score=intersection/(count+sum(a.bit_count()for a in crop)-intersection)
                if score>strongest[0]:strongest=score,(round((x+tw/2)*w/width),round((y+th/2)*h/height))
    if strongest[1] is not None and strongest[0]>=.69:return node(*strongest[1],"Cast"),round(strongest[0],3)
    return None,round(strongest[0],3)
