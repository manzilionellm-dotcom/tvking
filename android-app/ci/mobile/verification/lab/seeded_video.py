"""Prepare a known source on a blank emulator, then exercise the actual home and player."""
import re,subprocess,time
from xml.etree import ElementTree as ET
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
    def counts():
        try:return list(map(int,adb('shell','/data/local/tmp/seven-catalog-read',db,timeout=6).split(',')))
        except (ValueError,subprocess.SubprocessError):return None
    before=counts()
    emit('fixture-db-counts',stage='after-seed',expected=count,counts=before)
    if before!=[count,count]:raise RuntimeError("controlled database failed its read-only count after setup")
    launch()
    # Startup may first publish its empty Home, then replace it with the saved catalogue.
    stop=time.monotonic()+(105 if count==6000 else 58)
    start=time.monotonic();restarted=False
    while time.monotonic()<stop:
        try:root=tree()
        except (OSError,ET.ParseError,subprocess.SubprocessError):
            time.sleep(.25);continue
        labels=[caption(n) for n in root.iter("node") if n.get('package')==PACKAGE]
        if any(CHANNEL.search(v) or re.search(r"\bLABGROUP\d{3}\b",v,re.I) for v in labels):break
        if not restarted and time.monotonic()-start>35:
            present=counts();emit('fixture-db-counts',stage='empty-home-after-35s',expected=count,counts=present)
            if present!=[count,count]:raise RuntimeError("controlled catalogue no longer present in application database")
            adb('shell','am','force-stop',PACKAGE);launch();restarted=True
        time.sleep(.3)
    else:
        emit('fixture-db-counts',stage='empty-home-deadline',expected=count,counts=counts())
        raise TimeoutError("fixture rows did not become visible on Home after database restoration")
    for _ in range(10):
        root=tree();cut=dock_top(root,PACKAGE)
        for row in root.iter("node"):
            if row.get("package")==PACKAGE and re.fullmatch(r"Lab00000A",caption(row),re.I) and row.get("clickable")=="true":
                l,t,r,b=bounds(row)
                if r>l and b>t+22 and (not cut or t+30<cut):
                    emit("controlled-source",mode="blank disposable fixture DB, visible first actual Home channel",count=count,selectable=True);return row
        time.sleep(.18)
    try:
        node=open_fixture_group('LABGROUP000',r'LAB00000A')
    except TimeoutError as exc:
        if count not in (2,8):raise
        # On both mobile revisions this rail sends the selected channel and all visible
        # channels to playChannel. Record its absolute fixture index before issuing any zap.
        for attempt in range(4):
            try:root=tree()
            except (ET.ParseError,OSError,subprocess.SubprocessError):
                time.sleep(.2);continue
            cut=dock_top(root,PACKAGE)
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
