"""Hash the actual single installed Android base APK on the host, including API 25."""
import hashlib
import os
import re
import selectors
import subprocess
import time
import tempfile
from pathlib import Path

def _hash_once(package):
    if package not in ('com.manzilionellm.tvking','com.manzilionellm.tvking.lab'):
        raise ValueError('unexpected Android package')
    locations=subprocess.check_output(['adb','shell','pm','path',package],timeout=12,text=True).splitlines()
    if len(locations)!=1 or not locations[0].startswith('package:'):
        raise ValueError('single installed Android base APK required')
    path=locations[0][8:].strip()
    if not re.fullmatch(r'/data/app/[A-Za-z0-9_@+.=~/-]+/base\.apk',path):
        raise ValueError('invalid installed base APK path')
    digest=hashlib.sha256();size=0;end=time.monotonic()+180
    with subprocess.Popen(['adb','exec-out','cat',path],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as process:
        try:
            with selectors.DefaultSelector() as poll:
                poll.register(process.stdout,selectors.EVENT_READ)
                while True:
                    budget=end-time.monotonic()
                    if budget<=0 or not poll.select(budget):raise TimeoutError('reading installed Android APK timed out')
                    chunk=os.read(process.stdout.fileno(),1024*1024)
                    if not chunk:break
                    size+=len(chunk);digest.update(chunk)
            rc=process.wait(timeout=max(1,end-time.monotonic()))
        finally:
            if process.poll() is None:process.kill();process.wait(timeout=5)
    if rc or not size:raise RuntimeError('installed APK stream incomplete')
    return path,size,digest.hexdigest()


def installed_digest(package,expected=None,expected_size=None):
    observed=[]
    for attempt in range(2):
        try:
            path,size,digest=_hash_once(package)
            observed.append((size,digest))
            guest_bytes=int(subprocess.check_output(['adb','shell','stat','-c','%s',path],text=True,timeout=8).strip())
            if size==guest_bytes and (expected_size is None or size==expected_size) and (expected is None or digest==expected):
                return digest
            # ADB's sync protocol performs an independent fetch of the same installed path.
            with tempfile.TemporaryDirectory() as stage:
                target=Path(stage)/'installed-base.apk'
                subprocess.run(['adb','pull',path,str(target)],check=True,capture_output=True,timeout=180)
                length=target.stat().st_size
                with target.open('rb') as handle:second=hashlib.file_digest(handle,'sha256').hexdigest()
                observed.append((length,second))
                if length==guest_bytes and (expected_size is None or length==expected_size) and (expected is None or second==expected):
                    return second
        except (OSError,ValueError,subprocess.SubprocessError,TimeoutError) as exc:
            observed.append(type(exc).__name__)
        time.sleep(.6)
    raise RuntimeError('Installed hash/length verification failed: '+str(observed))
