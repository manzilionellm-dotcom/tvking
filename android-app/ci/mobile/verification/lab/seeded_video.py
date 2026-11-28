"""Prepare a known source on a blank emulator, then exercise the actual home and player."""
import re,subprocess,time
from catalog_view import CHANNEL, bounds, caption, dock_top
from labui import open_fixture_group,PACKAGE,adb,launch,locate,tap,accessibility,tree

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
    try:
        node=open_fixture_group('LABGROUP000',r'LAB00000A')
    except TimeoutError as exc:
        if count!=8:raise
        # On both mobile revisions this rail sends the selected channel and all visible
        # channels to playChannel. Record its absolute fixture index before issuing any zap.
        for attempt in range(4):
            root=tree();cut=dock_top(root,PACKAGE)
            choices=[]
            for candidate in root.iter('node'):
                title=caption(candidate)
                match=re.fullmatch(r'Lab(\d{5})a',title,re.I)
                l,t,r,b=bounds(candidate)
                if candidate.get('package')==PACKAGE and candidate.get('clickable')=='true' and match and r>l and t+35<(min(b,cut) if cut else b):
                    choices.append((int(match[1]),candidate))
            if choices:
                index,node=min(choices,key=lambda v:v[0])
                emit('fixture-route',selected_index=index,method='visible-home-channel',category_failure=str(exc)); break
            if attempt==0:launch()
            else:
                try:
                    home=locate(r'^(?:Home|Accueil)$',1)
                    if not accessibility(home,'click'):tap(home)
                except TimeoutError:pass
            time.sleep(.5)
        else:raise

    emit("controlled-source",mode="seeded empty fixture database before normal UI playback",count=count,selectable=True)
    return node
