"""Observations from the installed signed APK. Source, output surface and motion are independent."""
import os, re, subprocess, time, traceback
from pathlib import Path
from fullscreen_formats import source
from fullscreen_long import media_stats

def run(c):
    s, data = c.s, c.data
    root = Path(os.environ['RUNNER_TEMP'])
    folder = root/('emotion-media-'+c.profile)
    s.adb('push',str(root/'formats.jar'),'/data/local/tmp/emotionformats.jar')
    s.adb('shell','chmod','444','/data/local/tmp/emotionformats.jar')
    output=s.adb('shell','CLASSPATH=/data/local/tmp/emotionformats.jar app_process /system/bin FormatProbe')
    data['decoders']=dec=[]
    for sline in output.splitlines():
        p=re.fullmatch(r'video/(avc|hevc|av01) (\d+) (\d+) (\d+) (true|false) (true|false)',sline.strip())
        if p:
            dec.append([p[1],int(p[2]),int(p[3]),int(p[4]),p[5]=='true',p[6]=='true'])
    data['display']=s.device_info()
    c.save('capabilities')
    assert dec
    data['cases']=cases=[]
    # Playback of high-resolution sources only on decoders declaring support at the exact rate.
    target=1
    for width,height,rate,codec in ((1920,1080,30,'avc'),(1280,720,25,'avc'),
            (1920,1080,30,'hevc'),(3840,2160,25,'avc'),(3840,2160,25,'hevc'),
            (7680,4320,25,'avc'),(7680,4320,25,'hevc')):
        test=[codec,width,height,rate]
        row=dict(i=len(cases)+1,test=test,executed=False)
        cases.append(row)
        allowed=[m for m in dec if m[:4]==test and m[4]]
        if not allowed:
            row['skip']='decoder does not advertise requested size and rate'
            c.save()
            continue
        row['advertisesHardware']=any(m[5] for m in allowed)
        row['passed']=False
        try:
            path,meta=source(folder,width,height,rate,codec,target)
            row['source']=meta
            path.replace(folder/c.paths[target])
            before=c.counts()[target]
            s.adb('logcat','-c')
            row['executed']=True
            t=c.act(row,'sports' if target else 'direct')
            row['previewOk']=c.observed(row,'preview',t,target,limit=17)
            row['newSelection']=c.counts()[target]>before
            if row['previewOk']:
                t=c.act(row,'ok')
                row['fullOk']=c.observed(row,'full',t,target,full=True,limit=17)
                time.sleep(6)
                row['stillMoving']=c.observed(row,'afterSix',c.ms(),target,full=True,limit=6)
                seen=set()
                media_stats(s,seen)
                raw=s.adb('logcat','-d','-v','epoch','EmotionStats:I','*:S',check=False)
                for line in raw.splitlines():
                    m=re.match(r'^\s*(\d+\.\d+)\s+.*\bEmotionStats\s*:\s*(size \d+ \d+ (?:gl_output|renderer_callback))\s*$',line)
                    if m: seen.add((float(m[1]),m[2]))
                row['media3']=sorted(seen)
                t=c.act(row,'back')
                row['returnOk']=c.observed(row,'back',t,target)
                row['passed']=all(row[k] for k in ('previewOk','newSelection','fullOk','stillMoving','returnOk')) and s.require_alive()==c.pid
            target=1-target
        except Exception as exc:
            row['error']=type(exc).__name__
            row['lines']=[x.lineno for x in traceback.extract_tb(exc.__traceback__)]
        c.save()
    c.save('done')
    return all(r.get('passed',True) for r in cases)
