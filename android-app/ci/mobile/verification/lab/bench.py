import hashlib,json,os,pathlib,re,shutil,subprocess,sys,time,zipfile
apk,out=map(pathlib.Path,sys.argv[1:3]);work=pathlib.Path(os.environ['RUNNER_TEMP'])/'codec-work';work.mkdir()
base='/data/local/tmp/seven-codec'
def run(args,**kwargs):return subprocess.check_output([str(x) for x in args],**kwargs)
def adb(*args):return run(['adb',*args],text=True).strip()
def log(stage,**values):
    with (out/'codec.jsonl').open('a') as f:f.write(json.dumps({'stage':stage,**values})+'\n')
def sha(p):
    with p.open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
def normalize(p,kind,ext):
    cmd=['ffmpeg','-nostdin','-v','error','-i',p,'-map','0:'+kind+':0','-c','copy','-f',ext,'pipe:']
    task=subprocess.Popen([str(x)for x in cmd],stdout=subprocess.PIPE)
    with task.stdout as f:dig=hashlib.file_digest(f,'sha256').hexdigest()
    assert task.wait()==0;return dig
def packets(p,kind):
    # Compare normalized elementary access units and declared timestamps separately.
    frames=json.loads(run(['ffprobe','-v','error','-select_streams',kind+':0','-show_entries','packet=pts_time,dts_time,duration_time','-of','json',p]))['packets']
    pts=[float(x['pts_time']) for x in frames]
    return [round(t-pts[0],6) for t in pts]
def observe(kind,mode,source,copy):
    m=json.loads(run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',copy]))
    pts0,pts1=packets(source,'v'),packets(copy,'v')
    a0,a1=packets(source,'a'),packets(copy,'a')
    from math import inf
    log('file',kind=kind,mode=mode,sha256=sha(copy),bytes=copy.stat().st_size,duration_s=m['format']['duration'],
        streams=[{k:s.get(k) for k in ('codec_name','duration','start_time','sample_rate','channels')} for s in m['streams']],
        audio_adts_equal=normalize(source,'a','adts')==normalize(copy,'a','adts') if kind=='long' else None,
        video_count=[len(pts0),len(pts1)],audio_count=[len(a0),len(a1)],
        max_normalized_video_pts_diff_us=round(1e6*max(abs(x-y)for x,y in zip(pts0,pts1))),
        max_normalized_audio_pts_diff_us=round(1e6*max(abs(x-y)for x,y in zip(a0,a1))))
def main():
    here=pathlib.Path(__file__).parent
    adb('shell','mkdir','-p',base+'/lib')
    libs=work/'lib';libs.mkdir()
    with zipfile.ZipFile(apk)as z:
        for n in z.namelist():
            if re.fullmatch(r'lib/x86_64/lib(?:avcodec|avdevice|avfilter|avformat|avutil|ffmpegkit|ffmpegkit_abidetect|swresample|swscale)\.so',n):
                (libs/pathlib.Path(n).name).write_bytes(z.read(n))
    adb('push',str(libs)+'/.' ,base+'/lib')
    assert len(list(libs.glob('*.so')))==9
    log('artifact',apk=sha(apk),libs={p.name:sha(p) for p in libs.iterdir()})
    home=pathlib.Path(os.environ['ANDROID_HOME'])
    jar=sorted(home.glob('platforms/android-*/android.jar'))[-1];d8=sorted(home.glob('build-tools/*/d8'))[-1]
    cls=work/'classes';cls.mkdir();bundle=work/'bin';bundle.mkdir()
    run(['javac','-source','8','-target','8','-classpath',jar,'-d',cls,here/'Converter.java'])
    run([d8,'--min-api','25','--lib',jar,'--output',bundle,cls/'seven/lab/Converter.class'])
    raw=work/'codec.jar'
    with zipfile.ZipFile(raw,'w')as z:z.write(bundle/'classes.dex','classes.dex')
    adb('push',str(raw),base+'/tool.jar');adb('shell','chmod','0444',base+'/tool.jar')
    installed=adb('shell','pm','path','com.manzilionellm.tvking.lab').splitlines()[0].removeprefix('package:')
    adb('shell','cp',installed,base+'/mobile.apk');adb('shell','chmod','0444',base+'/mobile.apk')
    assert adb('shell','sha256sum',base+'/mobile.apk').split()[0]==sha(apk)
    from media_fixture import make_clip
    clip=make_clip(work,'A')
    for kind in ('long','ac3'):
        src=work/(kind+'.ts')
        run(['ffmpeg','-nostdin','-v','error','-y','-stream_loop','-1','-i',clip,'-t','600' if kind=='long' else '7','-map','0:v','-map','0:a','-c:v','copy','-c:a','copy' if kind=='long' else 'ac3','-f','mpegts',src])
        adb('push',str(src),base+'/'+src.name)
        cmd=f"CLASSPATH={base}/tool.jar LD_LIBRARY_PATH={base}/lib app_process /system/bin seven.lab.Converter {base}/mobile.apk {base}/lib {kind}"
        proc=subprocess.run(['adb','shell',cmd],capture_output=True,text=True,timeout=900)
        rows=[]
        for line in proc.stdout.splitlines():
            if line.startswith('SEVEN_RESULT '):
                _,_,mode,rc,elapsed=line.split();rows.append([mode,int(rc),int(elapsed)])
            if line.startswith('SEVEN_ERROR '):log('error',detail=line[:600])
        log('runtime',input=kind,sha256=sha(src),code=proc.returncode,trials=rows,android=adb('shell','getprop','ro.build.version.sdk'))
        for mode in ('encode','copy'):
            if not any(m==mode and rc==0 for m,rc,t in rows):continue
            dest=work/(kind+'-'+mode+'.mp4');adb('pull',base+'/'+dest.name,str(dest));observe(kind,mode,src,dest);dest.unlink()
        if not rows:raise RuntimeError('APK FFmpegKit Java path not exercised')
main()
