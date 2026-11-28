"""Prepare a known source on a blank emulator, then exercise the actual home and player."""
import re,subprocess,time
from labui import PACKAGE,adb,launch,locate,tap,accessibility

def create_and_open(count,scroll,emit):
    db=f"/data/user/0/{PACKAGE}/app_flutter/tv_king.db"
    stop=time.monotonic()+55
    while time.monotonic()<stop:
        q=subprocess.run(["adb","shell","test","-s",db],capture_output=True)
        if q.returncode==0:break
        time.sleep(.3)
    else:raise RuntimeError("application database not created on first boot")
    time.sleep(.8)
    adb("shell","am","force-stop",PACKAGE)
    adb("shell","/data/local/tmp/seven-seed-video",db,str(count))
    uid=adb("shell","stat","-c","%u",db)
    assert uid.isdigit() and int(uid)>=10000
    adb("shell",f"chown {uid}:{uid} {db}*")
    launch()
    time.sleep(1)
    for tries in range(10):
        try:node=locate('LABGROUP000',2);break
        except TimeoutError:
            if tries>=2:scroll(1)
    else:raise TimeoutError("preloaded category invisible")
    if not accessibility(node,"click"):
        scroll(1);time.sleep(.45);tap(locate('LABGROUP000',4))
    node=locate(r'LAB00000A',12)
    emit("controlled-source",mode="seeded empty fixture database before normal UI playback",count=count,selectable=True)
    return node
