"""Independent MediaStore polling stays alive after a touched Stop even if a UI observation fails."""
import hashlib,json,re,subprocess,sys,threading,time
from pathlib import Path
from labui import PACKAGE
class GalleryObserver:
    def __init__(self,env):
        self.env=env;self.out=Path(sys.argv[2])/'independent-gallery.jsonl';self.quit=threading.Event();self.finished=set();self.prior=None
    def emit(self,event,**info):
        with self.out.open('a') as f:f.write(json.dumps(dict(event=event,host_s=time.monotonic(),**info))+'\n')
    def get(self):
        query=['adb','shell','content','query','--uri','content://media/external/video/media','--projection','_id:owner_package_name:mime_type:relative_path:_display_name:is_pending:_size']
        r=subprocess.run(query,capture_output=True,text=True,timeout=8);found=[]
        if r.returncode:return None
        for line in r.stdout.splitlines():
            q=dict(re.findall(r'(?:^Row: \d+ |, )([a-z_]+)=([^,]*)',line))
            if q.get('owner_package_name')!=PACKAGE or q.get('relative_path','').rstrip('/')!='Movies/7 MOTION' or q.get('mime_type')!='video/mp4' or not q.get('_display_name','').startswith('7MOTION_'):continue
            ident=q.get('_id','');size=q.get('_size','')
            if ident.isdigit():found.append(dict(row=int(ident),size=int(size) if size.isdigit() else None,pending=q.get('is_pending')))
        return sorted(found,key=lambda v:v['row'])
    def monitor(self):
        while not self.quit.is_set():
            try:rows=self.get()
            except (OSError,subprocess.SubprocessError):rows=None
            if rows is not None and rows!=self.prior:
                self.emit('gallery-row-transition',rows=rows);self.prior=rows
                self.finished.update(r['row'] for r in rows if r['pending']=='0' and r['size'])
            self.quit.wait(.45)
    def __enter__(self):
        self.worker=threading.Thread(target=self.monitor,daemon=True);self.worker.start();return self
    def finish(self):
        data=Path(sys.argv[2])/'media-trials.jsonl'
        records=[json.loads(l) for l in data.read_text().splitlines()] if data.exists() else []
        stopped=[r for r in records if r.get('task')=='rec-action'and r.get('action')=='stop-touched']
        # Each job starts on an empty fixture. This standalone job is for the ten-minute capture.
        if stopped and not self.finished:
            self.emit('waiting-after-stop',seconds_since_stop=round(time.monotonic()-stopped[-1]['host_s'],3))
            limit=stopped[-1]['host_s']+370
            while not self.finished and time.monotonic()<limit:time.sleep(.4)
        if stopped and self.finished:
            pending=[r for r in self.finished if not any(x.get('task')=='public-file-analysis'and x.get('row')==r for x in records)]
            for row in pending:
                try:self.emit('independent-file-proof',row=row,**self.env['media_file'](row,600))
                except (OSError,ValueError,subprocess.SubprocessError) as ex:self.emit('independent-probe-failed',row=row,error=type(ex).__name__)
    def __exit__(self,*args):
        self.quit.set();self.worker.join(timeout=12)
