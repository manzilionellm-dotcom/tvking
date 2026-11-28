"""Scoped SSDP test route and a protocol canary, independently reported."""
import subprocess,time
from pathlib import Path
from labui import adb
class LocalDiscovery:
    def __init__(self,here,work,host):
        self.here=Path(here);self.work=Path(work);self.host=host;self.proc=None
    def start(self):
        program=self.work/'ssdp-loop'
        subprocess.run(['cc','-static','-O2',str(self.here/'ssdp_loop.c'),'-o',str(program)],check=True)
        adb('push',str(program),'/data/local/tmp/ssdp-loop')
        adb('shell','chmod','755','/data/local/tmp/ssdp-loop')
        def configure(*args):return subprocess.run(['adb','shell',*args],capture_output=True).returncode
        link=configure('ip','link','set','lo','multicast','on')
        route=configure('ip','route','replace','239.255.255.250/32','dev','lo','src','127.0.0.1','table','local')
        self.log=self.work/'ssdp-loop-counts';self.file=self.log.open('w')
        self.proc=subprocess.Popen(['adb','shell','/data/local/tmp/ssdp-loop','listen',self.host],stdout=self.file,stderr=subprocess.DEVNULL)
        for _ in range(30):
            if self.log.exists() and 'ready' in self.log.read_text():break
            time.sleep(.1)
        queried=subprocess.run(['adb','shell','ip','route','get','239.255.255.250'],capture_output=True,text=True)
        only_loop=queried.returncode==0 and ' dev lo ' in (' '+queried.stdout+' ')
        # This root canary sets both IP_MULTICAST_IF=127.0.0.1 and TTL=0.
        probe=configure('/data/local/tmp/ssdp-loop','probe',self.host)
        return dict(kernel_route_loopback=only_loop,configure_route=route,configure_link=link,canary_rc=probe,receiver_alive=self.proc.poll() is None)
    def stop(self):
        if self.proc:
            subprocess.run(['adb','shell','pkill','-f','^/data/local/tmp/ssdp-loop listen '],capture_output=True)
            self.proc.terminate();self.file.close()
        events=self.log.read_text().splitlines() if hasattr(self,'log') and self.log.is_file() else []
        subprocess.run(['adb','shell','ip','route','del','239.255.255.250/32','dev','lo','table','local'],capture_output=True)
        return dict(canary_responses=events.count('canary'),application_responses=events.count('application-search'))
