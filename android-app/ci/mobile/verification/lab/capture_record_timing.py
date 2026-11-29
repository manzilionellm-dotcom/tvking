"""Read only the controlled LAB input bytes still present before the recording is finalised."""
import json, os, re, shlex, shutil, subprocess, time
from pathlib import Path
from container_probe import tracks

def save_input(env,trial,phase):
    out=env['out'];pkg=env['PACKAGE']
    assert pkg=='com.manzilionellm.tvking.lab'
    folder='/sdcard/Android/data/'+pkg+'/files/Recordings'
    alternate='/data/user/0/'+pkg+'/app_flutter/Recordings'
    files=subprocess.run(['adb','shell','find',folder,alternate,'-iname','*.ts'],capture_output=True,text=True,timeout=9)
    options=[v.strip() for v in files.stdout.splitlines() if v.startswith((folder+'/',alternate+'/')) and v.lower().endswith('.ts')
             and re.fullmatch(r"[\w. /-]+",v.strip(),re.ASCII)]
    if len(options)!=1:return None
    dest=out/f'private-capture-{trial}.ts'
    tmp=dest.with_suffix('.saving')
    with tmp.open('wb') as fd:
        p=subprocess.run(['adb','exec-out','cat',shlex.quote(options[0])],stdout=fd,stderr=subprocess.DEVNULL,timeout=25)
    if p.returncode or tmp.stat().st_size<188*16:
        tmp.unlink(missing_ok=True);return None
    tmp.replace(dest)
    return dest.stat().st_size

def inspect(env,trial,output_id,letter):
    out=env['out'];root=env['source_dir']
    raw=out/f'private-capture-{trial}.ts';final=root/f'saved-{output_id}.mp4'
    out_file=out/f'public-{trial}.mp4';shutil.copyfile(final,out_file)
    reffile=root/f'{letter}.mp4'
    details=dict(trial=trial,programme=letter,final=tracks(out_file),reference_clip=tracks(reffile))
    if raw.exists():
        data=raw.read_bytes();details['recorded_TS']=tracks(raw);found=[]
        for origin in root.glob(f'origin-{letter}-*.ts'):
            with origin.open('rb')as f:origin_bytes=f.read(64*1024*1024)
            comparisons=[]
            for sample_offset in (0,188*30,188*140):
                needle=data[sample_offset:sample_offset+188*100]
                if len(needle)<188*100:continue
                pos=origin_bytes.find(needle)
                if pos>=0:comparisons.append([sample_offset,pos,pos-sample_offset])
            if not comparisons:continue
            anchor=comparisons[0][2]
            # The origin is live. Extract a bounded in-order window around the exact first byte
            # of the application TS, retaining packet distances and timestamps on both sides.
            a=max(0,anchor-2*150000);a-=a%188
            b=min(len(origin_bytes),anchor+3*150000);b-=b%188
            sample=out/f"origin-window-{trial}-{origin.stem}.ts";sample.write_bytes(origin_bytes[a:b])
            known=tracks(sample)
            previous=[x for x in known['video_keys'] if int(x.get('pos',10**12))+a<anchor]
            future=[x for x in known['video_keys'] if int(x.get('pos',-10**12))+a>=anchor]
            found.append(dict(session=origin.stem,matches=comparisons,source_window_start=a,first_recorded_byte=anchor,
                source_window=known,prior_intra=previous[-1] if previous else None,next_intra=future[0] if future else None))
        details['origin_correspondence']=found
    (out/f'pts-{trial}.json').write_text(json.dumps(details,indent=2))
