"""Read visible Gboard controls on a synthetic AVD when its accessibility tree is empty."""
import collections,csv,io,os,re,subprocess
from PIL import Image
def capture():
 data=subprocess.check_output(['adb','exec-out','screencap','-p'],timeout=12)
 im=Image.open(io.BytesIO(data)).convert('RGB');im.load()
 return im
def tap(im,x,y):
 s=subprocess.check_output(['adb','shell','wm','size'],text=True,timeout=8)
 sizes=re.findall(r'(\d+)x(\d+)',s);w,h=map(int,sizes[-1])
 if (im.width>im.height)!=(w>h):w,h=h,w
 subprocess.run(['adb','shell','input','tap',str(round(x*w/im.width)),str(round(y*h/im.height))],check=True,timeout=8)
def board(im):
 sc=im.resize((180,round(im.height*180/im.width)));w,h=sc.size
 rows=[]
 for y in range(round(h*.35),round(h*.94),2):
  mask=[x for x in range(w) if (lambda c:c[0]>=170 and 3<=c[2]-c[0]<=34 and max(c)-min(c)<44)(sc.getpixel((x,y)))]
  if len(mask)>w*.06 and max(mask)-min(mask)>w*.45:rows.append((min(mask),y,max(mask),y))
 if len(rows)<12:return None
 groups=[];g=[]
 for row in rows:
  if g and row[1]-g[-1][1]>9:groups.append(g);g=[]
  g.append(row)
 groups.append(g);g=max(groups,key=len)
 if len(g)<12 or g[-1][1]-g[0][1]<h*.12:return None
 q=lambda seq: sorted(seq)[len(seq)//2]
 rat=im.width/w
 return tuple(round(k*rat) for k in (q([r[0] for r in g]),g[0][1],q([r[2] for r in g]),g[-1][1]))
def grid(im,r):
 left,top,right,bottom=r;w=right-left;h=bottom-top
 # Gboard's real four-square menu is the first toolbar control, above the QWERTY row.
 a,b,c,d=round(left),round(top),round(left+w*.12),round(top+h*.145)
 area={(x,y) for y in range(max(0,b),min(im.height,d)) for x in range(max(0,a),min(im.width,c)) if max(im.getpixel((x,y)))<98}
 blobs=[]
 while area:
  point=area.pop();q=[point];comp=[point]
  while q:
   x,y=q.pop()
   for other in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
    if other in area:area.remove(other);q.append(other);comp.append(other)
  x0=min(p[0] for p in comp);x1=max(p[0] for p in comp);y0=min(p[1] for p in comp);y1=max(p[1] for p in comp)
  if .007*w < x1-x0 < .035*w and .007*w < y1-y0 < .035*w and .65<(y1-y0)/(x1-x0)<1.5:blobs.append(((x0+x1)/2,(y0+y1)/2))
 for x,y in blobs:
  for side in [v for v in blobs if .014*w<v[0]-x<.036*w and abs(v[1]-y)<w*.006]:
   delta=side[0]-x
   if all(any(abs(x2-tx)<w*.006 and abs(y2-y-delta)<w*.009 for x2,y2 in blobs) for tx in (x,side[0])):return x+delta/2,y+delta/2
 return None
def floating_item(im,r):
 left,top,right,bottom=r;zone=im.crop((left,top,right,bottom));zone.thumbnail((820,900))
 b=io.BytesIO();zone.save(b,format='PNG')
 proc=subprocess.run(['tesseract','stdin','stdout','--psm','11','tsv'],input=b.getvalue(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env={**os.environ,'OMP_THREAD_LIMIT':'1'},timeout=8)
 for row in csv.DictReader(io.StringIO(proc.stdout.decode(errors='replace')),delimiter='\t'):
  if re.fullmatch('floating|flottant',row.get('text','').strip(),re.I):
   return left+(int(row['left'])+int(row['width'])/2)*(right-left)/zone.width,top+(int(row['top'])+int(row['height'])/2)*(bottom-top)/zone.height
 return None
