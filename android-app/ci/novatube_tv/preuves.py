"""Ne rapprocher que des sources synthétiques, sans capture du panneau de production."""
from pathlib import Path
import math, json, statistics, subprocess, base64, io, shutil
from PIL import Image,ImageDraw,ImageFont
root=Path('preuves')
root.mkdir(exist_ok=True)
def stats(values):
    ok=sorted(x for x in values if isinstance(x,(int,float)) and x>=0)
    return dict(n=len(values),ok=len(ok),fail=len(values)-len(ok),median=round(statistics.median(ok),4) if ok else None,
      p95=ok[math.ceil(.95*len(ok))-1] if ok else None)
def thumb(path,img):
    s=io.BytesIO()
    img=img.convert('RGB')
    img.thumbnail((442,254))
    img.save(s,format='JPEG',quality=78)
    print('VUE',path,base64.b64encode(s.getvalue()).decode())
def frame(path,t):
    b=subprocess.check_output(['ffmpeg','-loglevel','error','-ss',str(max(t,0)),'-i',str(path),'-frames:v','1','-f','image2pipe','-vcodec','png','-'])
    return Image.open(io.BytesIO(b)).convert('RGB')
def emit(path,obj):
    data=json.dumps(obj,ensure_ascii=False,separators=(',',':'))
    print('QA',path,data)
    (root/path).write_text(json.dumps(obj,indent=2,ensure_ascii=False))
for folder in sorted(Path('base').glob('*/*')):
    if not folder.is_dir(): continue
    which=folder.parent.name
    dest=root/which
    dest.mkdir(exist_ok=True)
    name=folder.name.split('-')[-1]
    if (folder/'recherche.json').exists():
        for path in folder.glob('*.json'):
            shutil.copyfile(path,dest/path.name)
        for path in folder.glob('*.png'):
            shutil.copyfile(path,dest/path.name)
            thumb(which+'-'+path.stem,Image.open(path))
        data=json.loads((folder/'recherche.json').read_text())
        rows=data['results']
        emit(which+'-recherche.json',{'index_ms':data['index_us']/1000,'ms':stats([x['us']/1000 if x['ok'] else None for x in rows]),'detail':rows})
        continue
    if not (folder/'lab.json').exists():continue
    data=json.loads((folder/'lab.json').read_text())
    shutil.copyfile(folder/'lab.json',dest/(name+'.json'))
    for raw in folder.glob('*.jsonl'):shutil.copyfile(raw,dest/raw.name)
    s={k:data[k] for k in ['version','code','sha256','state','error','system','diagnostics','stability','screen','density','captures'] if k in data}
    s['panel']={k:v for k,v in data.get('panel',{}).items() if k not in ['samples','continued']}
    for category in ['zaps','cold','wake','reconnect']:
        if not data.get(category):continue
        samples=data[category]
        def checked(e):
            if category=='wake' and not e.get('sleep_observed'):return None
            if category=='reconnect' and (not e.get('routes_absent') or not e.get('new_segment') or e.get('segments_while_cut')):return None
            return e.get('motion_s')
        vals=[checked(e) for e in samples]
        s[category]={'seconds':stats(vals),'raw':vals,'initial':stats([e.get('first_confirmed_frame_s') for e in samples])}
        if category=='cold':s['process']=stats([e.get('process_to_motion_s') for e in samples])
    if 'burst' in data:s['burst']=[data['burst'].get('motion_s'),data['burst'].get('settled')]
    if name=='video':
        vid=folder/'parcours.mp4'
        events=data.get('video',{}).get('events',[])
        s['events']=events
        if vid.exists() and events:
            shutil.copyfile(vid,dest/'parcours.mp4')
            for stamp,event in events:
                for key,offset,filename in [('Ouverture de NovaTube',1.8,'demarrage'),('Liste de chaines visible',1.2,'chaines'),('OK sur Mire Alpha',.55,'commandes'),('Mire Alpha en mouvement',1,'lecture'),('Mire Bravo en mouvement',1,'zapping')]:
                    if not event.startswith(key):continue
                    img=frame(vid,stamp+offset).crop((0,0,960,540))
                    img.save(dest/(filename+'.png'))
                    thumb(which+'-'+filename,img)
    if name=='telephone':
        for path in folder.glob('*.png'):
            thumb(which+'-'+path.stem,Image.open(path))
            shutil.copyfile(path,dest/path.name)
        if (folder/'telephone.mp4').is_file():shutil.copyfile(folder/'telephone.mp4',dest/'telephone.mp4')
    emit(which+'-'+name+'-bilan.json',s)
