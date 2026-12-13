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

    def buttons(self,name):
        # Sur l'APK, l'OCR fusionne les légendes des deux boutons arrondis.
        # Mesurer les deux surfaces réellement peintes, vérifier icônes et texte
        # contrastés, toucher le centre puis vérifier l'effet côté récepteur.
        for _ in range(6):
            with Image.open(self.screenshot(name)) as frame:
                im=frame.convert('RGB')
                w,h=im.size
                def bounds(color):
                    dots=[(x,y) for x in range(w//5,w*4//5,3) for y in range(h*55//100,h*85//100,3)
                          if max(abs(a-b) for a,b in zip(im.getpixel((x,y)),color))<=2]
                    if len(dots)<600: return None
                    xs,ys=zip(*dots)
                    return (min(xs),min(ys),max(xs),max(ys))
                primary=bounds((115,205,195))
                stop=bounds((42,52,49))
                if primary and stop and primary[2]<stop[0]:
                    points=[]
                    for index,(left,top,right,bottom) in enumerate((primary,stop)):
                        assert right-left>130 and bottom-top>=68
                        ink=sum((max(im.getpixel((x,y)))<65 if index==0 else min(im.getpixel((x,y)))>140)
                                for x in range(left+21,right-21) for y in range(top+20,bottom-19))
                        assert ink>=100,'Légende invisible'
                        points.append(((left+right)//2,(top+bottom)//2))
                    return points
            time.sleep(1)
        raise AssertionError('Deux commandes tactiles non visibles')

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
        # Laisser à la route le temps de pivoter et de redimensionner son canevas.
        # La touche physique ne sélectionne pas automatiquement le premier champ.
        from xml.etree import ElementTree as ET
        def edit():
            time.sleep(2)
            for attempt in range(6):
                found = self.words()
                urls = [(w,x,y) for w,x,y in found if w in ('url','http','m3uurl') and .25<y/self.height<.85]
                if urls:
                    return self.width//2,urls[0][2]
                if self.width==1280 and self.height==720 and any(w=='source' and y<170 for w,x,y in found) and any(w=='m3u' and abs(y-346)<25 for w,x,y in found):
                    return (640,346)
                try:
                    self.accessibility_point('M3U URL|http://|URL M3U')
                    for n in ET.fromstring((self.out/'current-ui.xml').read_text()).iter('node'):
                        if n.get('class')!='android.widget.EditText' or n.get('package')!=self.package: continue
                        coords=[int(x) for x in re.findall('[0-9]+',n.get('bounds',''))]
                        if len(coords)==4:
                            x,y,r,b=coords
                            if r>x and b>y: return (x+r)//2,(y+b)//2
                except (OSError, ET.ParseError):
                    pass
                if any(w=='xtream' for w,x,y in found) and attempt==1:
                    self.tap(self.lab_import_button())
                time.sleep(1)
        field=edit()
        assert field,'Champ M3U absent'
        self.tap(field)
        self.step('Champ URL touché',point=field)
        self.adb('shell','input','text','http://127.0.0.1:18999/review.m3u')
        time.sleep(1)
        self.key('KEYCODE_ENTER',3)
        if not self.lab_home(4) and not self.find('mire',timeout=2):
            cta=self.accessibility_point('connect.*load|connexion.*charg|connect and load')
            if cta: self.tap(cta)
            elif self.find('source|url',timeout=2):
                self.adb('shell','input','swipe','600','550','600','100','500')
                time.sleep(1)
                cta=self.find('connect|load',timeout=3)
                if cta:self.tap(cta)
        self.step('Formulaire soumis',fixture_requests=sum(e['event']=='http' and 'review.m3u' in e.get('request','') for e in self.history()))
        point=None
        for i in range(5):
            point=self.find('mire',bounds=(0.13,0,0.65,1),timeout=2)
            if point: break
            tile=self.find('live|direct|channels|chaines',timeout=3)
            if tile:
                self.tap(tile)
                if i==1 and self.find('tonight|soir',timeout=1):
                    self.key('KEYCODE_DPAD_CENTER',1)
                if self.find('mire',bounds=(0.13,0,0.65,1),timeout=2): continue
            if i>=1:
                point=self.accessibility_point('mire locale',region=(.13,0,.68,1))
                if point: break
            time.sleep(1)
        if not point:
            point=self.accessibility_point('mire locale',region=(.13,0,.65,1))
        self.tap(point)
        if not self.cast_point(5) and not self.accessibility_point('cast to a tv|cast vers une tv'):
            self.key('KEYCODE_DPAD_CENTER',3)
        self.step('Sélection visible de la chaîne de contrôle')
        self.local_pattern_motion()
        self.report['before']=self.report.pop('local_playback_motion')
        (self.out/'before.png').write_bytes((self.out/'04-local-playback.png').read_bytes())
        self.step('Mire en mouvement dans le lecteur local',opens=len(self.native()))
        self.tap(self.cast_point(12) or self.accessibility_point('cast to a tv|cast vers une tv'))
        # « No receiver » ne constitue pas un choix. Le récepteur doit avoir
        # répondu à la requête GET du téléphone, puis être visible sous son nom.
        for _ in range(45):
            if any(e['event']=='device_description' and e.get('host','').endswith(':18998') for e in self.history()): break
            time.sleep(.35)
        self.screenshot('picker')
        assert any(e['event']=='device_description' and e.get('host','').endswith(':18998') for e in self.history()),'Descripteur non demandé par le téléphone'
        p=self.accessibility_point(r'NOVATUBE QA Receiver') or self.find('receiver',timeout=6)
        assert p,'Le récepteur n’est pas proposé'
        start=time.monotonic_ns()
        self.tap(p)
        self.step('Récepteur choisi')
        self.require_state('PLAYING',65)
        time.sleep(2)
        for _ in range(3):
            visible={word for word,x,y in self.words()}
            if 'paused' in visible and 'receiver' in visible: break
            got=self.accessibility_point('^ *Got it *$|^ *Compris *$',resource=':id/ok$',package='com.android.systemui')
            if got:
                self.tap(got)
                continue
            if 'viewing' in visible and 'screen' in visible and 'got' in visible:
                self.tap(self.find('got',timeout=2))
                continue
            self.allow_notifications()
        time.sleep(1)
        self.screenshot('remote')
        assert self.accessibility_point('playback paused on this device|lecture en pause sur cet appareil',package=self.package) or self.find('paused',timeout=3),'Statut local non visible'
        buttons=self.buttons('remote')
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
        self.tap(buttons[0])
        self.require_state('PAUSED_PLAYBACK')
        self.screenshot('remote-paused')
        self.tap(self.buttons('remote-paused')[0])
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
        self.tap(self.buttons('remote-return')[1])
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
            (s.out/'test-state.txt').write_text(json.dumps([e['event'] for e in s.history() if e['event']!='http']))
            s.step("Diagnostic de la mire locale", connections=s.native(), requests=len(s.history()), receiver=s.receiver()['state'])
        except Exception:
            pass
        raise
