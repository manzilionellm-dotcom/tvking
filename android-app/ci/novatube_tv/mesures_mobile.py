"""Exécute le même chronomètre sur téléphone API 36 avec cible tactile."""
from pathlib import Path
src=Path('lab_scenario.py').read_text()
assert 'def navigate(' in src
src=src.replace('feature:android.software.leanback','feature:android.hardware.touchscreen').replace('expected_tv_36','expected_phone_36').replace('android.intent.category.LEANBACK_LAUNCHER','android.intent.category.LAUNCHER').replace('Android TV emulator','Android phone emulator')
src=src.replace('    api = shell(','''    shell('settings','put','system','accelerometer_rotation','0')
    shell('settings','put','system','user_rotation','1')
    shell('settings','put','secure','immersive_mode_confirmations','confirmed')
    api = shell(''')
src=src[:src.index('def navigate(')]+"""
def navigate(start, result, limit, movie=None):
    # L'émulateur mobile travaille en paysage sur les deux versions.
    last = -100.
    while CLOCK()-start < limit:
        rows = labels(True)
        names = [name for name,_,_ in rows] if rows!='grid' else []
        if rows=='grid' or ('alpha' in names and 'bravo' in names) or names.count('mire')>=2:
            result['grid_s']=elapsed(start)
            return True
        if any(t in names for t in ('movies','films','series','tonight','favorites')):
            result.setdefault('home_s',elapsed(start))
            live=next(((x,y) for t,x,y in rows if t in ('live','direct') and x<.3 and y<.7),None)
            if live and CLOCK()-last>8:
                shot=capture()
                shell('input','tap',str(round(shot.width*live[0])),str(round(shot.height*live[1])))
                last=CLOCK()
        time.sleep(.65)
    return False

""" +src[src.index('def start_activity('):]
src=src.replace("    key(OK)\n    report.update(movement(action,'A'))","""    key(OK)
    report.update(movement(action,'A',30))
    if report.get('motion_s') is None:
        # Conserver une preuve de l'échec, sans état d'activation éventuel.
        img=capture()
        ImageDraw.Draw(img).rectangle([0,int(img.height*.68),img.width,img.height],fill='#071612')
        img.save(Path(sys.argv[1])/'echec.png')""")
src=src.replace('capture().save(folder/\'cold-failed.png\')','pass')
Path('phone_series.py').write_text(src)
