"""Film de démonstration isolé. Les séries chiffrées utilisent un autre émulateur.

Les repères de temps dans le bandeau utilisent l'horloge de l'hôte au
lancement des commandes ADB. Ils ne mesurent pas la latence de la dalle.
Aucun écran du panel réel ni secret de l'admin local n'est enregistré.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from lab_scenario import (PKG, CLOCK, adb, shell, streams, start_activity, provision,
                          navigate, open_first, change, movement, elapsed)


class AndroidFilm:
    def __init__(self, path):
        self.target = path
        self.hide = True
        self.journal = []
        self.remote = '/sdcard/nt-test-run.mp4'
        self.zero = CLOCK()
        self.process = subprocess.Popen(
            ['adb','-s',os.environ['ANDROID_SERIAL'],'shell','screenrecord',
             '--size','960x540','--bit-rate','3200000','--time-limit','175',self.remote],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        self.stage = 'Ouverture de NovaTube MAX TV'
        time.sleep(1)
        if self.process.poll() is not None:
            raise RuntimeError('screenrecord_unavailable')

    @property
    def stage(self):
        return self.journal[-1][1]

    @stage.setter
    def stage(self, title):
        self.journal.append([elapsed(self.zero),title])

    def finish(self):
        if self.process.poll() is None:
            shell('pkill','-2','-x','screenrecord',check=False)
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                self.process.wait(timeout=8)
        src = Path(os.environ['RUNNER_TEMP'])/'raw-android.mp4'
        adb('pull',self.remote,str(src),timeout=45)
        if not src.is_file() or src.stat().st_size<10000:
            raise RuntimeError('no_android_movie')
        dims = subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
            '-show_entries','stream=duration,width,height,nb_frames','-of','json',str(src)])
        meta = json.loads(dims)['streams'][0]
        if (meta['width'],meta['height']) != (960,540):
            raise RuntimeError('unexpected_resolution')
        duration = float(meta['duration'])
        # Cacher la zone de l'identifiant local tant que la liste n'est pas reconnue.
        reveal = next((stamp for stamp,label in self.journal if label.startswith('Liste de chaines visible')),duration)
        filters = [f"drawbox=x=0:y=255:w=960:h=285:color=0x0B1626:t=fill:enable='lt(t,{reveal})'",
            'pad=960:606:0:0:color=0x0B1626',
            "drawtext=text='NOVATUBE MAX TV    /    Android TV 36 emulee    /    Atlas local    /    HLS de test':fontsize=15:fontcolor=0xa8c6ce:x=18:y=552"]
        for i,(start,label) in enumerate(self.journal):
            end = self.journal[i+1][0] if i+1<len(self.journal) else 182
            filters.append(f"drawtext=fontsize=19:fontcolor=white:x=18:y=576:text='{label}':enable='gte(t,{start})*lt(t,{end})'")
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-i',str(src),'-vf',','.join(filters),
                        '-an','-fps_mode','vfr','-pix_fmt','yuv420p','-c:v','libx264','-threads','2','-preset',
                        'veryfast','-crf','18','-movflags','+faststart',str(self.target)],check=True,timeout=240)
        return {'source':meta,'events':self.journal,'audio':False}


def run(folder):
    assert os.environ['ANDROID_SERIAL'].startswith('emulator-')
    assert shell('getprop','ro.build.version.sdk') == '36'
    assert 'feature:android.software.leanback' in shell('pm','list','features')
    component = shell('cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN',
                      '-c','android.intent.category.LEANBACK_LAUNCHER',PKG).splitlines()[-1]
    assert component.startswith(PKG+'/')
    panel = {}
    report = {'state':'incomplete','panel':panel,'capture':'Android screenrecord, demonstration only'}
    with streams() as evidence:
        movie = AndroidFilm(folder/'parcours.mp4')
        poll = None
        try:
            start_activity(component)
            # Laisser le temps de voir le premier écran avant le geste du panel.
            time.sleep(6)
            origin, poll = provision(panel, movie)
            if not navigate(origin,panel,90,movie):
                raise RuntimeError('no_grid')
            time.sleep(2)
            open_first(panel,origin,evidence,movie)
            if not panel.get('motion_s'):
                panel['continued'] = movement(CLOCK(),'A',8)
                if not panel['continued']['motion_s']:
                    raise RuntimeError('no_motion_A')
            movie.stage = 'Mire Alpha en mouvement'
            time.sleep(4)
            movie.stage = 'Zapping vers Mire Bravo'
            report['demo_zap'] = change('B')
            if not report['demo_zap']['motion_s']:
                raise RuntimeError('no_motion_B')
            movie.stage = 'Mire Bravo en mouvement'
            time.sleep(4)
            movie.stage = 'Retour sur Mire Alpha'
            report['return'] = change('A')
            time.sleep(3)
            report['state']='complete'
        finally:
            if poll:
                poll.set()
            try:
                report['video']=movie.finish()
            finally:
                (folder/'lab.json').write_text(json.dumps(report,indent=2)+'\n')

if __name__ == '__main__':
    run(Path(sys.argv[1]))
