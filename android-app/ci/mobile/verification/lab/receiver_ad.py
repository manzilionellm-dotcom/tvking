import re
import subprocess
from pathlib import Path
from labui import PACKAGE,adb

class Ad:
    def __init__(self,entry,work,host):self.entry=Path(entry);self.work=Path(work);self.host=host
    def start(self):
        if PACKAGE!='com.manzilionellm.tvking.lab':raise RuntimeError('LAB only')
        uid=re.search(r' uid:(\d+)',adb('shell','cmd','package','list','packages','-U',PACKAGE))[1]
        binary=self.work/'receiver-ad'
        subprocess.run(['cc','-O2','-static',str(self.entry/'ssdp-lab-advertise.c'),'-o',str(binary)],check=True)
        adb('push',str(binary),'/data/local/tmp/seven-ad');adb('shell','chmod','755','/data/local/tmp/seven-ad')
        self.log=(self.work/'advertisements').open('w')
        self.p=subprocess.Popen(['adb','shell','/data/local/tmp/seven-ad',uid,self.host],stdout=self.log,stderr=subprocess.STDOUT)
    def stop(self):
        if getattr(self,'p',None):
            subprocess.run(['adb','shell','pkill','-f','^/data/local/tmp/seven-ad '],capture_output=True)
            self.p.terminate();self.log.close()
        f=self.work/'advertisements'
        return sum(map(int,re.findall(r'advertisements=(\d+)',f.read_text()))) if f.exists() else 0
