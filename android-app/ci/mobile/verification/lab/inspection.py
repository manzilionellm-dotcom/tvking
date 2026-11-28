import traceback,time,json,hashlib,subprocess,sys
from pathlib import Path
from labui import adb,PACKAGE,launch,press,locate,tap,tree
from screen_audit import snapshot
apk,dest=map(Path,sys.argv[1:3])
report=dest/'fresh-UI.jsonl'
def stage(name,**kw):
    with report.open('a') as f:f.write(json.dumps(dict(stage=name,t=time.monotonic(),**kw))+'\n')
installed=adb("shell","pm","path",PACKAGE).splitlines()[0].removeprefix("package:")
with apk.open('rb') as handle:
    digest=hashlib.file_digest(handle,'sha256').hexdigest()
assert adb("shell","sha256sum",installed).split()[0]==digest
stage('installed',sha256=digest)
adb("shell","pm","set-permission-flags",PACKAGE,"android.permission.POST_NOTIFICATIONS","user-set","user-fixed")
adb("logcat","-c");launch()
for t in (2,5,15,30):
    time.sleep(t)
    stage('screen',after_s=t,ui=snapshot())
    try:
        tap(locate(r"Add an M3U list|Ajouter une liste M3U",.8))
        locate(r"My own source|Ma source perso",3)
        stage('interactive-home',ui=snapshot()); break
    except TimeoutError: pass
else:
    crash=adb("logcat","-d","-b","crash","-v","brief")
    import re
    stage('timeout',pids=adb("shell","pidof",PACKAGE) if subprocess.run(["adb","shell","pidof",PACKAGE],capture_output=True).returncode==0 else None,
          frames=re.findall(r'(?:\bat |Caused by: )([A-Za-z_$][\w.$<>]+)',crash)[:15])
    sys.exit(1)
