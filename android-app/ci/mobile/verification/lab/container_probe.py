import hashlib,json,re,subprocess,sys
from pathlib import Path

def tracks(path):
    def listing(stream):
        args=['ffprobe','-v','quiet','-select_streams',stream,'-show_packets','-show_entries','packet=pts_time,dts_time,pos,flags,size','-of','json',str(path)]
        p=subprocess.run(args,capture_output=True,text=True,timeout=30)
        if p.returncode not in (0,):return []
        return [{k:v for k,v in row.items() if k in ('pts_time','dts_time','pos','flags','size')} for row in json.loads(p.stdout).get('packets',[]) if 'pts_time'in row]
    a=listing('a:0');v=listing('v:0');keys=[x for x in v if 'K' in x.get('flags','')]
    head=subprocess.run(['ffprobe','-v','quiet','-select_streams','v:0','-read_intervals','%+4','-show_frames','-show_entries','frame=pts_time,key_frame,pict_type','-of','json',str(path)],capture_output=True,text=True,timeout=20)
    first_decoded=json.loads(head.stdout).get('frames',[])[:3] if head.returncode==0 else []
    def delta(video):
        return round((float(video['pts_time'])-float(a[0]['pts_time']))*1000,2) if a and video else None
    return dict(bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        audio_first=a[:3],video_first=v[:3],video_keys=keys[:6],audio_packets=len(a),video_packets=len(v),
        video_minus_audio_ms=delta(v[0] if v else None),first_key_minus_audio_ms=delta(keys[0] if keys else None),
        first_decoded=first_decoded,first_video_is_key=bool(v and 'K' in v[0].get('flags','')))
