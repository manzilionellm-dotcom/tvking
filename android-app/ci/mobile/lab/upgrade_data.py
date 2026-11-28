"""Check a populated disposable installation across adb install -r, with original IDs."""
import json
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from labui import adb, PACKAGE, launch, press, locate

PREFIX = 'VGhpcyBpcyB0aGUgcHJlZml4IGZvciBhIGxpc3Qu!'
PREF_KEY = 'flutter.tv_playback_positions'


def check(base, candidate, out, install):
    assert adb("shell","getprop","ro.kernel.qemu")=="1"
    install(base, True)
    launch();locate("Add an M3U list",45)
    adb("shell","am","force-stop",PACKAGE)
    # On injecte une installation peuplée dans l'ancien schéma pour reproduire
    # une mise à jour, y compris une progression réellement décodable par Flutter.
    db = "/data/user/0/"+PACKAGE+"/app_flutter/tv_king.db"
    tool = "/data/local/tmp/seven-lab-compat"
    before=adb("shell",tool,"seed",db)
    assert before=="1,1,1"
    prefs = "/data/user/0/"+PACKAGE+"/shared_prefs/FlutterSharedPreferences.xml"
    xml=ET.fromstring(adb("shell","cat",prefs))
    for n in list(xml):
        if n.get('name')==PREF_KEY: xml.remove(n)
    item=json.dumps(dict(key="lab.film",positionMs=73000,durationMs=155000,
        updatedAt=1795600000000,name="Fixture Film",streamUrl="http://127.0.0.1:18749/movie/A.mp4",isEpisode=False))
    ET.SubElement(xml,'string',{'name':PREF_KEY}).text=PREFIX+json.dumps([item])
    subprocess.run(["adb","shell","tee",prefs],input=ET.tostring(xml),stdout=subprocess.DEVNULL,check=True)
    launch();locate("Fixture Group|Fixture Seven A|Fixture Film",40)
    install(candidate,False)
    launch();locate("Fixture Group|Fixture Seven A|Fixture Film",40)
    adb("shell","am","force-stop",PACKAGE)
    after=adb("shell",tool,"verify",db)
    stored=ET.fromstring(adb("shell","cat",prefs)).find(f"string[@name='{PREF_KEY}']")
    positions=[json.loads(v) for v in json.loads(stored.text.removeprefix(PREFIX))]
    pos=next(r['positionMs'] for r in positions if r['key']=='lab.film')
    data=dict(method="app schema plus synthetic persisted user data",old_counts=before,new_counts=after,
              position_before_ms=73000,position_after_ms=pos,home_after_upgrade=True)
    (out/"populated-upgrade.json").write_text(json.dumps(data,indent=2))
    assert before==after and pos==73000
