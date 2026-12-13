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
src=src.replace('def capture_one():','''def capture_one():
    try:
        return capture_raw()
    except (ValueError,OSError,subprocess.SubprocessError):
        # Un échec du prélèvement ne doit pas arrêter les 30 min.
        raw=adb('exec-out','screencap','-p',binary=True,timeout=24)
        with Image.open(io.BytesIO(raw)) as im:
            return im.convert('RGB')

def capture_raw():''')
src=src.replace("""                shot=capture()
                shell('input','tap',str(round(shot.width*live[0])),str(round(shot.height*live[1])))
                last=CLOCK()""","""                # La rotation paysage est verrouillée à 1440 × 720.
                try:
                    shell('input','tap',str(round(1440*live[0])),str(round(720*live[1])))
                    last=CLOCK()
                except subprocess.SubprocessError:
                    result['tap_errors']=result.get('tap_errors',0)+1""")
src=src.replace("    raise SystemExit(report['error']) from None","""    if isinstance(err,subprocess.SubprocessError):
            import traceback
            report['line_numbers']=[f.lineno for f in traceback.extract_tb(err.__traceback__)]
        raise SystemExit(report['error']) from None""")
Path('phone_series.py').write_text(src)
