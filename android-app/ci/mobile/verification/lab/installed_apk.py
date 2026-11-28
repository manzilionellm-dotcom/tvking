"""Hash the actual single installed Android base APK on the host, including API 25."""
import hashlib
import os
import re
import selectors
import subprocess
import time

def installed_digest(package):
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
    return digest.hexdigest()
