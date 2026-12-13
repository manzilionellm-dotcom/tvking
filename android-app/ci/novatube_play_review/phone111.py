"""Vraie installation MAX, mire sans données client, récepteur DLNA simulé."""
import argparse, json, os, re, time
from pathlib import Path
from PIL import Image
from record_review import Scenario, PLAY_PACKAGE, displayed_pattern

class Phone(Scenario):
    def tap(self,p):
        assert p,'Contrôle obligatoire absent'
        self.adb('shell','input','tap',str(p[0]),str(p[1]))
        time.sleep(1.0)

    def history(self):
        return [json.loads(row) for row in (self.out/'receiver-events.jsonl').read_text().splitlines() if row.endswith('}')]

    def native(self):
        return [(e['event'],e['cid']) for e in self.history() if e.get('client')=='native']

    def require_state(self,expected,limit=20):
        end=time.monotonic()+limit
        while time.monotonic()<end:
            value=self.receiver()
            if value['state']==expected and (expected!='PLAYING' or value['decoded_frames']>=10):
                return value
            time.sleep(.25)
        raise RuntimeError('État DLNA non confirmé '+expected)

    def run(self):
        package=self.adb('shell','dumpsys','package',self.package)
        assert re.search(r'versionCode=1795880015\b', package)
        path=self.adb('shell','pm','path',self.package).strip().removeprefix('package:')
        assert self.adb('shell','sha256sum',path,timeout=90).split()[0]==self.expected_digest
        self.report.update(base_sha256=self.expected_digest,version='1.0.11',source=self.expected_source)
        self.step('Android 14 • APK de base vérifié')
        self.screenshot('boot')
        # Le bouton d’ajout peut être au-dessus du milieu en paysage.
        p=self.accessibility_point(r'm3u',package=self.package) or self.find('m3u',timeout=24)
        if not p: p=self.lab_import_button()
        self.tap(p)
        if not self.find('url|http|exemple|source|link|lien|address|adresse|m3u8|example',timeout=8):
            assert self.accessibility_point('http|URL|address|M3U')
        self.adb('shell','input','text','http://127.0.0.1:18999/review.m3u')
        self.key('KEYCODE_ENTER',3)
        if not self.lab_home(5) and not self.find('mire',timeout=2):
            self.key('KEYCODE_DPAD_CENTER',2)
        point=None
        for i in range(10):
            point=self.find('mire',bounds=(0.13,0,0.65,1),timeout=2)
            if point: break
            tile=self.find('live|direct|channels|chaines',timeout=3)
            if tile: self.tap(tile)
            time.sleep(1)
        if not point:
            point=self.accessibility_point('mire locale',region=(.13,0,.65,1))
        self.tap(point)
        if not self.cast_point(3):
            self.key('KEYCODE_DPAD_CENTER',3)
        self.local_pattern_motion()
        self.report['before']=self.report.pop('local_playback_motion')
        (self.out/'before.png').write_bytes((self.out/'04-local-playback.png').read_bytes())
        self.step('Mire en mouvement dans le lecteur local',opens=len(self.native()))
        self.tap(self.cast_point(12) or self.accessibility_point('cast to a tv|cast vers une tv'))
        p=self.find('receiver',timeout=7) or self.accessibility_point(r'NOVATUBE QA Receiver') or self.find('receiver',timeout=15)
        assert p,'Le récepteur n’est pas proposé'
        start=time.monotonic_ns()
        self.tap(p)
        self.require_state('PLAYING',65)
        self.allow_notifications()
        time.sleep(2)
        self.screenshot('remote')
        assert self.accessibility_point('playback paused on this device|lecture en pause sur cet appareil',package=self.package) or self.find('paused',timeout=3),'Statut local non visible'
        assert self.accessibility_point('stop casting|arrêter le cast') or self.find('stop',timeout=3),'Commande arrêt absente'
        with Image.open(self.out/'remote.png') as frame:
            assert displayed_pattern(frame)[1]<5
            assert frame.convert('L').getextrema()[1]>150
        state1=self.receiver()
        time.sleep(4)
        state2=self.receiver()
        assert state2['decoded_frames']>state1['decoded_frames']+20
        starts=[cid for ev,cid in self.native() if ev=='media_connection_started']
        closes=[cid for ev,cid in self.native() if ev=='media_connection_closed']
        first=next(e for e in self.history() if e['event']=='first_real_frame_decoded' and e['monotonic_ns']>=start)
        self.step('Télécommande visible au premier plan',first_decoded_ms=round((first['monotonic_ns']-start)/1e6,1),
                  native_opened=len(starts),native_closed=len(closes),frames_before=state1['decoded_frames'],
                  frames_after=state2['decoded_frames'])
        assert starts and set(starts)==set(closes),'Vérification du flux local à examiner'
        self.tap(self.accessibility_point(r'^\s*pause\s*$') or self.find('pause',timeout=4))
        self.require_state('PAUSED_PLAYBACK')
        self.screenshot('remote-paused')
        self.tap(self.accessibility_point(r'resume|reprendre') or self.find('resume|reprendre',timeout=4))
        self.require_state('PLAYING')
        self.step('Pause et reprise via les boutons de l’écran')
        self.key('KEYCODE_HOME',3)
        s1=self.receiver()
        time.sleep(8)
        s2=self.receiver()
        assert s2['state']=='PLAYING' and s2['decoded_frames']>s1['decoded_frames']+30
        assert self.service('during-cast')[0]
        self.step('Récepteur toujours en lecture en arrière-plan',delta_frames=s2['decoded_frames']-s1['decoded_frames'])
        self.adb('shell','am','start','-n',self.component)
        time.sleep(3)
        assert self.native()==[(e['event'],e['cid']) for e in self.history() if e.get('client')=='native' and e['cid'] in starts], 'Ouverture locale avant arrêt'
        self.tap(self.accessibility_point('stop casting|arrêter le cast') or self.find('stop',timeout=4))
        self.require_state('STOPPED')
        self.local_pattern_motion()
        self.report['after']=self.report.pop('local_playback_motion')
        assert any(cid not in starts for ev,cid in self.native() if ev=='media_connection_started')
        assert not self.service('stopped')[0]
        self.report['validated']=True
        self.step('Retour à la lecture locale, nouvelle connexion et mouvement vérifiés')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for arg in ('out','serial','component','package','expected-version','expected-digest'):
        parser.add_argument('--'+arg,required=True)
    a=parser.parse_args()
    assert a.package==PLAY_PACKAGE and a.expected_version=='1795880015'
    s=Phone(Path(a.out),a.serial,1795880015,os.environ['NOVATUBE_BUILD_COMMIT'],34,a.package,a.expected_digest)
    s.component=a.component
    s.lab_mode="cast"  # Activer les relectures ADB sûres du banc sur l’émulateur neuf.
    s.report["lab_scenario"]="cast"
    try:
        s.run()
    except Exception as e:
        s.step('Contrôle interrompu',error=type(e).__name__)
        try:
            visible=[(w,x,y) for w,x,y in s.words() if w in 'add m3u url playlist provider cast receiver home live channels movies favorites mire locale direct novatube max pause stop casting paused play resume options ok confirm next settings source code select search category error failed loading connect retry continue activate ready import'.split()]
            (s.out/'last-screen.txt').write_text(json.dumps(visible))
        except Exception:
            pass
        raise
