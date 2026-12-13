"""Formats indépendants du contrôle d'ouverture. Flux unique, sans ABR et sans compte."""
import json
import os
import subprocess as sp
import time
from pathlib import Path


def source(folder,width,height,rate,encoder,color):
    codec={'avc':'libx264','hevc':'libx265','av1':'libaom-av1'}[encoder]
    options=['-preset','ultrafast','-crf','22']
    if encoder=='hevc':
        options+=['-x265-params','pools=2:frame-threads=2:log-level=error']
    if encoder=='av1':
        options=['-usage','realtime','-cpu-used','8','-row-mt','1','-crf','36','-b:v','0']
    # Une mire de 2 s répétée sans pause, avec un bip et un témoin visuel.
    fmt='matroska' if encoder=='av1' else 'mpegts'
    path=folder/'next.stream'
    small=folder/'reference.mkv'
    box='cyan' if color==0 else 'magenta'
    sp.run(['ffmpeg','-loglevel','error','-y','-filter_threads','1','-f','lavfi','-i',
            f'testsrc2=size={width}x{height}:rate={rate}','-f','lavfi','-i',
            'sine=frequency=440:sample_rate=48000','-t','2','-vf',
            f"drawbox=x=iw*0.39:y=ih*0.39:w=iw*0.22:h=ih*0.22:color={box}:t=fill,drawbox=x=iw*0.8:y=ih*0.07:w=iw*0.04:h=ih*0.04:color=white:t=fill:enable='lt(t,0.15)'",
            '-af',"volume=0:enable='gte(t,0.15)'",'-threads','3','-c:v',codec]+options+[
            '-pix_fmt','yuv420p','-color_trc','bt709','-colorspace','bt709','-color_primaries','bt709',
            '-g',str(rate),'-c:a','aac','-b:a','64k',str(small)],check=True,timeout=115)
    sp.run(['ffmpeg','-loglevel','error','-y','-stream_loop','19','-i',str(small),
            '-c','copy','-f',fmt,str(path)],timeout=45,check=True)
    probe=json.loads(sp.check_output(['ffprobe','-v','error','-select_streams','v:0',
          '-show_entries','stream=codec_name,width,height,avg_frame_rate,color_transfer:format=bit_rate,duration',
          '-of','json',str(path)],timeout=15))
    assert (probe['streams'][0]['width'],probe['streams'][0]['height'])==(width,height)
    return path,dict(stream=probe['streams'][0],container=fmt,**probe['format'])


def run(c):
    folder=Path(os.environ['RUNNER_TEMP'])/('emotion-media-'+c.profile)
    data=c.data
    data['formats']=[]
    # Avant chaque sélection, on remplace uniquement le fichier inactif,
    # par renommage atomique. Les deux chemins restent ceux de la liste locale.
    for i, test in enumerate([
        (1920,1080,30,'avc'),(3840,2160,30,'avc'),(1920,1080,30,'avc'),
        (3840,2160,30,'avc'),(7680,4320,30,'avc'),(3840,2160,30,'avc'),
        (1920,1080,60,'avc'),(1280,720,50,'avc'),(1920,1080,30,'hevc'),
        (3840,2160,25,'hevc'),(1920,1080,30,'av1'),(1280,720,25,'av1')],1):
        row=dict(i=i,requested=test,passed=False)
        data['formats'].append(row)
        c.save('format-%02d'%i)
        target=i%2
        try:
            new, meta=source(folder,*test,target)
            row['source']=meta
            new.replace(folder/c.paths[target])
        except (sp.SubprocessError, OSError, AssertionError) as e:
            row['generationFailed']=type(e).__name__
            # Maintenir l'alternance, sans l'attribuer au format absent.
            c.act(row,'sports' if target else 'direct')
            continue
        before=c.counts()
        t=c.act(row,'sports' if target else 'direct')
        ok=c.observed(row,'picture',t,target)
        row['requests']=c.counts()[target]-before[target]
        row['sameProcess']=c.s.require_alive()==c.pid
        row['passed']=bool(ok and row['requests']>0 and row['sameProcess'])
        c.save()
    c.save('done')
    return all(x['passed'] for x in data['formats'])
