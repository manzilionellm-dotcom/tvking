"""Read and verify the published bytes from the disposable Android Gallery."""
import hashlib
import re
import shlex
import subprocess
import time


def run(*args,timeout=55):
    return subprocess.check_output(args,text=True,timeout=timeout,stderr=subprocess.DEVNULL).strip()


def digest(path):
    with path.open('rb') as item:
        return hashlib.file_digest(item,'sha256').hexdigest()


def verified_copy(uri,local,emit):
    if not re.fullmatch(r'content://media/external/video/media/[0-9]+',uri):
        raise ValueError('Unexpected fixture media URI')
    record=run('adb','shell','content','query','--uri',uri,'--projection','_data:_size')
    match=re.search(r'_data=(.+?),\s*_size=(\d+)',record)
    if not match or not re.fullmatch(r'/storage/emulated/0/Movies/7 MOTION/7MOTION_[^/\r\n]+\.mp4',match[1],re.IGNORECASE):
        raise RuntimeError('The video row does not identify the public 7 MOTION movie')
    path,expected=match[1],int(match[2])
    remote='toybox sha256sum '+shlex.quote(path)
    before=run('adb','shell',remote,timeout=90).split()[0]
    if not re.fullmatch(r'[a-f0-9]{64}',before):raise RuntimeError('Android did not hash the public file')
    valid=False
    try:
        with local.open('wb') as f:
            rc=subprocess.run(['adb','exec-out','content','read','--uri',uri],stdout=f,stderr=subprocess.DEVNULL,timeout=120).returncode
        valid=rc==0 and local.stat().st_size==expected and digest(local)==before
        emit('public-file-transport',method='content.read',published_size=expected,bytes_read=local.stat().st_size,sha256_matches_device=valid)
    except subprocess.TimeoutExpired:
        emit('public-file-transport',method='content.read',published_size=expected,bytes_read=local.stat().st_size,timeout=True)
    if not valid:
        subprocess.run(['adb','pull',path,str(local)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=160,check=True)
        valid=local.stat().st_size==expected and digest(local)==before
        emit('public-file-transport',method='adb pull Gallery public file',published_size=expected,bytes_read=local.stat().st_size,sha256_matches_device=valid)
    if not valid or run('adb','shell',remote,timeout=90).split()[0]!=before:
        raise RuntimeError('Public Movie bytes disagree with Android MediaStore size or Android SHA-256')
    emit('public-file-hash',published_size=expected,sha256=before)


def inspect(local,emit):
    result=subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(local)],capture_output=True,text=True,timeout=150)
    if result.returncode:
        words=result.stderr.lower()
        markers=[s for s in ('moov atom not found','invalid data','invalid atom','partial file','end of file','permission denied') if s in words]
        emit('public-file-ffprobe',return_code=result.returncode,recognized_diagnostics=markers)
        raise RuntimeError('ffprobe rejected bytes verified against the Gallery file')
    return result.stdout
