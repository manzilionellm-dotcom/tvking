"""Create a local 400 MiB empty recording volume in the disposable AVD app's mount namespace."""
import contextlib,re,subprocess
from labui import adb,PACKAGE

@contextlib.contextmanager
def recording_volume():
    if PACKAGE!='com.manzilionellm.tvking.lab' or adb('shell','id','-u')!='0' or '1' not in (adb('shell','getprop','ro.kernel.qemu'),adb('shell','getprop','ro.boot.qemu')):
        raise RuntimeError('requires the isolated rooted QA AVD')
    pid=adb('shell','pidof',PACKAGE).split()[0]
    if not pid.isdigit():raise RuntimeError('missing actual LAB pid')
    base='/storage/emulated/0/Android/data/'+PACKAGE+'/files/Recordings'
    original=adb('shell','cat','/proc/'+pid+'/cmdline').split('\x00')[0]
    if original!=PACKAGE:raise RuntimeError('unexpected app')
    def enter(*args):return subprocess.run(['adb','shell','nsenter','-t',pid,'-m','--',*args],capture_output=True,text=True,timeout=10)
    ready=enter('test','-d',base).returncode==0
    owner=enter('stat','-c','%u:%g',base).stdout.strip() if ready else ''
    mounted=False
    try:
        if not re.fullmatch(r'\d+:\d+',owner):
            yield None;return
        # Only the existing REC directory is covered. MediaStore and previous public items stay visible.
        uid,gid=owner.split(':')
        rc=enter('mount','-t','tmpfs','-o',f'size=400m,mode=0770,uid={uid},gid={gid}','seven-rec-qa',base)
        if rc.returncode!=0:
            yield None;return
        mounted=True
        stats=enter('df','-k',base);free=int(stats.stdout.splitlines()[-1].split()[-3])*1024
        if not 0<free<500*1024**2:raise RuntimeError('low recording-volume capacity unconfirmed')
        yield free
    finally:
        if mounted and enter('umount',base).returncode!=0:
            raise RuntimeError('could not restore recording volume in the disposable app namespace')
