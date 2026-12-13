"""Mesure indépendante du démarrage, sans Tesseract dans le chronomètre.
Les zones de texte proviennent des deux captures de mires du banc, aux mêmes
coordonnées que les versions comparées. Aucune image générée, aucun décodeur
OCR, aucune donnée d'activation. Les échecs restent dans la série.
"""
import base64, json, os, sys, time, zlib
from pathlib import Path
from types import SimpleNamespace
from PIL import Image, ImageChops, ImageFilter
import lab_scenario as tv
out = Path(sys.argv[1])
before = os.environ['LAB_SERIES']=='avant'
samples = {"avant": {"home": [[105, 82, 250, 109], "eJxjYBhcgP8AhpD9AwjNuO0AhtAlB4MDjA0g5t4H/AwcIKH/Bwyg6vY8kISo+n/A8nzqnAKwkIDNy+cNYKGbqcsugDXKqZ1WAQtpRq7dBzJ5/wP2uu7vYI36kSsXWICFGB90M4NVqUVabpsBFJr/QFKlG6JRzV8SbHwDA79N5/MGZNf/R+ENPgAAC4M7Xw=="], "alpha": [[382, 35, 464, 55], "eJxjYCAeJBgxMDCzMCQAmQVFDAzsUGYBgvmp4gNry50aGQaGik2FM3hanpWZMTBkbErm4Gk5lMzMwJC7KfkHx5FDyfJAplEygzyQaczAkA5kSqQcS04GMRNnCKQ8S05nYEgySvhgoHIn2Rpm/QGES7Az0QEA2+gkXg=="], "bravo": [[382, 92, 464, 111], "eJxjYCAAEooYGOQbwMwCEPMAhFnAwCABYVZ8qvkgcd4u2QbErNwhea4suYyBIXNTsoR8D3NaMgND7qbkH5Jn5M2cwUwGiTPVJkBmuhGQ6ZNskwxiJu6QP1MuA9SWZpTwQb7HXsKGkLNwAgDskCHg"]}, "apres": {"home": [[118, 89, 270, 120], "eJxjYBiKgP0PlOFpABPi/wdlvN2BIfRkBo8AgwKIpV/H+ICxAcj4/4MPqlVfjhHCAgoZnlw+DyzEzDx/TgFYqDhzzSSQkB3jschlF0BCvEG6+ndAQv8Yym/uewAWuqSuwwcREpFcYAEWupymA9Ko/ofZLHLbDJAQz8Rj6iDjFRgYH88EGV//AeZUeziLAY/QYAcAlAY3vw=="], "alpha": [[334, 43, 415, 63], "eJxjYCAeJBgxMDCzMCQAmQVFDAzsUGYBgvmp4gNry50aGQaGik2FM3hanpWZMTBkbErm4Gk5lMzMwJC7KfkHx5FDyfJAplEygzyQaczAkA5kSqQcS04GMRNnCKQ8S05nYEgySvhgoHIn2Rpm/QGES7Az0QEA2+gkXg=="], "bravo": [[334, 92, 415, 109], "eJxjYCAAEooYGOQbwMwCEPMAhFnAwCABYVZ8qvkgcd4u2QbErNwhea4suYyBIXNTsoR8D3NaMgND7qbkH5Jn5M2cwUwGiTPVJkBmuhGQ6ZNskwxiJu6QP1MuA9SWZpTwQb7HXsKGkLOAAAADMiHg"]}}
masks = {}
for name, (rect, pixels) in samples['avant' if before else 'apres'].items():
    l,t,r,b=rect
    marker=Image.frombytes('1',(r-l,b-t),zlib.decompress(base64.b64decode(pixels)))
    masks[name]=(rect,marker,marker.histogram()[-1])
def score(shot,name):
    box,mask,n=masks[name]
    a=shot.crop(box).convert('L').point(lambda k:255 if k>=122 else 0,'1')
    hit=ImageChops.logical_and(mask,a).histogram()[-1]
    return round(hit/max(n,a.histogram()[-1]),4)
def run(result):
    assert os.environ['ANDROID_SERIAL'].startswith('emulator-')
    assert 'feature:android.software.leanback' in tv.shell('pm','list','features')
    component = tv.shell('cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c','android.intent.category.LEANBACK_LAUNCHER',tv.PKG).splitlines()[-1]
    assert component.startswith(tv.PKG+'/')
    tv.start_activity(component)
    time.sleep(12)
    start, stop = tv.provision(result['panel'],SimpleNamespace())
    try:
        # attendre la réception de la liste de deux mires
        if not tv.navigate(start,result['panel'],120,SimpleNamespace()):
            raise RuntimeError('catalog')
    finally:
        stop.set()
    time.sleep(5)
    for i in range(20):
        row={'trial':i+1, 'samples':[]}
        result['trials'].append(row)
        try:
            tv.shell('am','force-stop',tv.PKG,timeout=30)
            time.sleep(1.6)
            assert not tv.shell('pidof',tv.PKG,check=False)
            launch=tv.CLOCK()
            desc=tv.shell('am','start','-W','-a','android.intent.action.MAIN','-c','android.intent.category.LEANBACK_LAUNCHER','-n',component,timeout=45)
            elapsed=tv.re.search(r'TotalTime: (\d+)',desc)
            row['android_total_ms']=int(elapsed[1]) if elapsed else None
            time.sleep(max(0,1.8-(tv.CLOCK()-launch)))
            tapped=None
            shot=None
            while tv.CLOCK()-launch < 52:
                try:
                    shot=tv.capture()
                except tv.subprocess.SubprocessError:
                    row['capture_errors']=row.get('capture_errors',0)+1
                    time.sleep(.65)
                    continue
                at=tv.elapsed(launch)
                h=score(shot,'home')
                a=score(shot,'alpha')
                b=score(shot,'bravo')
                row['samples'].append([at,h,a,b])
                if h>=.62 and (tapped is None or tv.CLOCK()-tapped>8):
                    row.setdefault('home_s',at)
                    tapped=tv.CLOCK()
                    tv.shell('input','tap','76','99')
                    row.setdefault('touch_s',round(tapped-launch,4))
                if min(a,b)>=.56:
                    row['grid_s']=at
                    if tapped is not None:row['touch_grid_s']=round(at-row['touch_s'],4)
                    break
                time.sleep(.15)
            if 'grid_s' not in row:
                row['error']='grid_unconfirmed'
            if shot is not None and (i in (0,10,19) or ('error' in row and i < 4)):
                shot.crop((0,0,490,128)).save(out/f'controle-{i+1}.png')
            time.sleep(max(0,12-(tv.CLOCK()-launch)))
        except Exception as e:
            row['error']=type(e).__name__
            import traceback
            row['line_numbers']=[x.lineno for x in traceback.extract_tb(e.__traceback__)]
            time.sleep(2)
        (out/'lab.json').write_text(json.dumps(result,indent=2))
    result['state']='complete'
if __name__=='__main__':
    data={'state':'incomplete','panel':{},'trials':[],'bench':'Android TV 36 • 960x540 • motifs Live/Movies/Series et deux mires • aucune OCR chronométrée','fields':['elapsed_s','home','alpha','bravo']}
    try:
        with tv.streams() as evidence:
            run(data)
    finally:
        (out/'lab.json').write_text(json.dumps(data,indent=2))
