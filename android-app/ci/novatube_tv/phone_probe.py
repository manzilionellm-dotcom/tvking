"""Téléphone émulé, aucune adresse de fournisseur. Les images initiales sont occultées."""
import os,sys,time,json,re,subprocess
from pathlib import Path
from types import SimpleNamespace
from PIL import ImageDraw
from lab_scenario import adb,shell,key,capture,labels,streams,provision,PKG,CLOCK,elapsed,read_marker
out=Path(sys.argv[1])
r={'state':'incomplete','device':'Android phone emulator','captures':[]}
def save():
    (out/'lab.json').write_text(json.dumps(r,indent=2))
def snap(name,limit=1):
    for attempt in range(3):
        try:
            img=capture()
            break
        except subprocess.SubprocessError:
            if attempt==2:raise
            time.sleep(2)
    if limit<1:
        ImageDraw.Draw(img).rectangle([0,int(limit*img.height),img.width,img.height],fill='#071612')
    img.save(out/(name+'.png'))
    r['captures'].append([name,img.size,limit])
    save()
def tap(x,y):
    image=capture()
    shell('input','tap',str(round(x*image.width)),str(round(y*image.height)))
def words():
    a=labels(True)
    return [] if a=='grid' else a
def movie():
    remote='/sdcard/nt-phone.mp4'
    proc=subprocess.Popen(['adb','-s',os.environ['ANDROID_SERIAL'],'shell','screenrecord','--bit-rate','3200000','--time-limit','41',remote],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    time.sleep(3)
    tap(.96,.155)
    time.sleep(10)
    key('KEYCODE_BACK')
    time.sleep(3)
    key('KEYCODE_DPAD_CENTER')
    time.sleep(10)
    key('KEYCODE_CHANNEL_DOWN')
    time.sleep(8)
    key('KEYCODE_CHANNEL_UP')
    proc.wait(timeout=65)
    if proc.returncode==0:
        adb('pull',remote,str(out/'telephone.mp4'),timeout=35)
try:
    r.update(api=shell('getprop','ro.build.version.sdk'),density=shell('wm','density'),
      version=re.search(r'versionName=([^\s]+)',shell('dumpsys','package',PKG))[1])
    assert r['api']=='36' and 'feature:android.software.leanback' not in shell('pm','list','features')
    component=shell('cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER',PKG).splitlines()[-1]
    assert component.startswith(PKG+'/')
    shell('settings','put','system','accelerometer_rotation','0')
    shell('settings','put','system','user_rotation','0')
    with streams() as evidence:
        shell('am','start','-n',component)
        time.sleep(13)
        snap('demarrage-portrait',.42)
        shell('settings','put','system','user_rotation','1')
        time.sleep(12)
        snap('demarrage-paysage',.42)
        panel=r['panel']={}
        origin,done=provision(panel,SimpleNamespace())
        try:
            last=0
            while CLOCK()-origin<125:
                data=words()
                names=[t for t,x,y in data]
                if ('alpha' in names and 'bravo' in names) or names.count('mire')>=2 or labels(True)=='grid':
                    r['grid_s']=elapsed(origin)
                    break
                if any(t in names for t in ['films','movies','series','tonight']):
                    direct=next(((x,y) for t,x,y in data if t in ['live','direct'] and y<.7),None)
                    if direct and CLOCK()-last>8:
                        snap('accueil',.75)
                        tap(*direct)
                        last=CLOCK()
                time.sleep(1)
            if 'grid_s' not in r:
                snap('inconnu',.42)
                r.update(error='grille_non_confirmee')
            else:
                time.sleep(6)
                snap('chaines-paysage')
                tap(.96,.155)
                time.sleep(3)
                snap('cast-recherche')
                time.sleep(10)
                snap('cast-vide')
                key('KEYCODE_BACK')
                time.sleep(3)
                shell('settings','put','system','user_rotation','0')
                time.sleep(9)
                snap('chaines-portrait')
                shell('settings','put','system','user_rotation','1')
                time.sleep(9)
                r['media']=len(evidence['A'])
                try: movie()
                except Exception as e: r['movie_error']=type(e).__name__
                snap('fin')
                r['state']='complete'
        finally:
            done.set()
finally:
    save()
