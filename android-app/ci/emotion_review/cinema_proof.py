"""One continuous screenrecord per AVD. Never mix filmed timings and benchmark trials."""
import json
import re
import subprocess
import time
import traceback
from smoke import HOME_ENTRY, MENU, RETRY, IMPORT_READY


def run(c):
    s, data, proof = c.s, c.data, c.proof
    checks = data['checks'] = {}
    data['device'] = s.device_info()
    data['interaction'] = 'D-pad' if c.tv else 'landscape touch'
    data['capture'] = 'Android screenrecord, no audio, continuous, not a latency measurement'

    def case(name, test):
        row = dict(i=len(checks)+1, passed=False)
        checks[name] = row
        c.save(name)
        try:
            row['passed'] = bool(test(row))
        except Exception as exc:
            row['error'] = type(exc).__name__
            row['lines'] = [x.lineno for x in traceback.extract_tb(exc.__traceback__)]
            if name != 'playlist':
                try:
                    (proof/(name+'-error.png')).write_bytes(c.screen())
                except Exception:
                    pass
        finally:
            c.save()

    def scale(value):
        for key in ('animator_duration_scale','transition_animation_scale'):
            s.adb('shell','settings','put','global',key,str(value))
            assert float(s.adb('shell','settings','get','global',key)) == value

    def intro_log():
        raw = s.adb('logcat','-d','-v','epoch','EmotionCinema:V','*:S',check=False)
        return [[float(t),e] for t,e in re.findall(
            r'(?m)^\s*(\d+\.\d+).*?EmotionCinema\s*:\s*(started|closed|reduced)\b',raw)]

    def audio():
        # Count only started AudioTracks attributed to this app by AudioService.
        p = s.adb('shell','cmd','package','list','packages','-U',s.package)
        uid = re.search(r'uid:(\d+)',p)
        if not uid:
            return None
        lines = s.adb('shell','dumpsys','audio',check=False).splitlines()
        tracks = [x for x in lines if 'AudioTrack' in x and 'piid:' in x and
                  re.search(r'u/pid:\s*'+uid[1]+'/',x) and 'state:' in x]
        return sum('state:started' in x for x in tracks) if tracks else None

    def recenter():
        s.launch()
        line = s.channels_list()
        s.select((line,),activate=False)
        s.wait_labels(('Aperçu vidéo de Emotion QA Direct',),timeout=20)
        s.wait_labels(('En direct',),timeout=30)
        c.pid = s.require_alive()

    def wait_power(wake):
        until = time.monotonic()+6
        while time.monotonic()<until:
            power = s.adb('shell','dumpsys','power',check=False)
            m = re.search(r'\bmWakefulness=(\w+)',power)
            if m and m[1] in (('Awake',) if wake else ('Dozing','Asleep','Dreaming')):
                return m[1]
            time.sleep(.25)
        return None

    def suspend(row,full=False):
        c.act(row,'sleep')
        try:
            row['sleep'] = wait_power(False)
            time.sleep(2)
        finally:
            t = c.act(row,'wake')
            s.key('KEYCODE_MENU')
        row['wake'] = wait_power(True)
        row['resumed'] = c.observed(row,'resumedFrame',t,0,full=full,limit=18)
        row['audioTracksAfter'] = audio()
        row['sameProcess'] = s.require_alive()==c.pid
        return bool(row['sleep'] and row['wake'] and row['resumed'] and row['sameProcess'])

    def launcher(row):
        # Start from an actual launcher icon if the AVD's launcher exposes it.
        # Fallback: system application details, with the installed icon and Open.
        s.key('KEYCODE_HOME')
        s.adb('shell','am','force-stop',s.package)
        if not c.tv:
            s.adb('shell','wm','fixed-to-user-rotation','enabled',check=False)
            s.set_rotation(1,strict=False)
            w,h = s.screen_size()
            s.adb('shell','input','swipe',str(w//2),str(int(h*.9)),
                  str(w//2),str(int(h*.1)),'400')
        else:
            s.adb('shell','input','keyevent','KEYCODE_ALL_APPS',check=False)
        time.sleep(1)
        title = re.search(r"(?m)^application-label:'([^']+)'",
                          (c.out/'badging.txt').read_text(errors='replace'))
        def target(labels,verify=False):
            for _ in range(10):
                root,_ = s.tree()
                if verify and title and not s.matching(root,(title[1],)):
                    return None
                hits = s.matching(root,labels)
                if not hits:
                    return None
                rect = s.bounds(hits[0])
                if not c.tv:
                    x,y = s.center(rect)
                    return lambda:s.adb('shell','input','tap',str(x),str(y))
                focus = [s.bounds(n) for n in root.iter('node')
                         if n.get('focused')=='true' and s.bounds(n)]
                if not focus:
                    return None
                cur = focus[-1]
                x,y = s.center(rect)
                if cur[0]<=x<=cur[2] and cur[1]<=y<=cur[3]:
                    return lambda:s.key('KEYCODE_DPAD_CENTER')
                s.key('KEYCODE_DPAD_'+s.dpad_direction(cur,rect))
            return None
        try:
            if title:
                click = target((title[1],))
                if click:
                    row['origin'] = 'launcher-icon'
                    return click
        except Exception:
            row['launcherUnavailable'] = True
        s.adb('shell','am','start','-W','-a','android.settings.APPLICATION_DETAILS_SETTINGS',
              '-d','package:'+s.package,check=False)
        try:
            click = target(('Open','Ouvrir','Launch'),verify=True)
            if click:
                row['origin'] = 'app-info-open'
                return click
        except Exception:
            row['settingsUnavailable'] = True
        row['origin'] = 'explicit-launcher-intent'
        category = 'LEANBACK_LAUNCHER' if c.tv else 'LAUNCHER'
        return lambda:s.adb('shell','am','start','-a','android.intent.action.MAIN',
                            '-c','android.intent.category.'+category,'-n',s.component)

    def film(row):
        scale(1)
        try:
            launch = launcher(row)
        except Exception as exc:
            row['launchSetupError'] = type(exc).__name__
            row['origin'] = 'explicit-launcher-intent'
            launch = lambda:s.adb('shell','am','start','-n',s.component)
        s.adb('shell','am','force-stop',s.package)
        row['cold'] = not s.adb('shell','pidof',s.package,check=False).strip()
        (proof/'origin.png').write_bytes(c.screen())
        s.adb('logcat','-c')
        # Keep the entire phone display after the portrait launcher turns.
        record = s.start_recording('Emotion-TV-'+c.profile,limit=175)
        try:
            t = c.ms()
            launch()
            time.sleep(2.5)
            if not s.adb('shell','pidof',s.package,check=False).strip():
                row['fallback'] = 'explicit-intent'
                t = c.ms()
                s.adb('shell','am','start','-n',s.component)
            c.pid = s.require_alive()
            row['coldMotion'] = c.observed(row,'coldFrame',t,0,limit=20)
            row['channels'] = bool(s.group_nodes(s.ready()))
            row['cinema'] = intro_log()
            row['audioTracksPreview'] = audio()
            c.save()
            if c.tv:
                s.select((c.line,),activate=False)
                row['hd'] = c.observed(row,'to1080',c.act(row,'sports'),1)
                row['sd'] = c.observed(row,'to720',c.act(row,'direct'),0)
                row['full'] = c.observed(row,'fullscreen',c.act(row,'ok'),0,full=True,limit=18)
                row['audioTracksFull'] = audio()
                time.sleep(1)
                row['back'] = c.observed(row,'returned',c.act(row,'back'),0)
                row['backFocus'] = c.same_row(row)
                row['resume'] = suspend(row)
                row['wakeFocus'] = c.same_row(row)
            time.sleep(1)
        finally:
            row['cinemaEnd'] = intro_log()
            c.logs()
            movie = s.stop_recording(record)
            target = proof/movie
            (c.out/movie).replace(target)
            info = subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
                     '-show_entries','stream=duration,width,height,nb_frames','-of','json',str(target)])
            row['recording'] = json.loads(info)['streams'][0]
            c.save()
        events = [e for _,e in row['cinemaEnd']]
        if 'started' in events and 'closed' in events:
            row['introStartCloseMs'] = round((row['cinemaEnd'][events.index('closed')][0]-
                                               row['cinemaEnd'][events.index('started')][0])*1000)
        return (row['cold'] and row['coldMotion'] and row['channels'] and
                row['origin']!='explicit-launcher-intent' and not row.get('fallback') and
                events.count('started')==1 and 'closed' in events and
                0 < row.get('introStartCloseMs',0) <= 2000 and
                int(row['recording']['nb_frames'])>1 and
                (not c.tv or all(row[x] for x in ('hd','sd','full','back','backFocus','resume','wakeFocus'))))

    def reduced(row):
        s.adb('shell','am','force-stop',s.package)
        scale(0)
        s.adb('logcat','-c')
        try:
            t = c.ms()
            s.adb('shell','am','start','-n',s.component)
            row['video'] = c.observed(row,'reducedFrame',t,0,limit=18)
            row['channels'] = bool(s.group_nodes(s.ready()))
            row['cinema'] = intro_log()
            events = [e for _,e in row['cinema']]
            return row['video'] and row['channels'] and 'reduced' in events and 'started' not in events
        finally:
            scale(1)

    def layout(row):
        recenter()
        root = s.wait_labels((c.line,))
        row['ratio'] = round((c.area[2]-c.area[0])/(c.area[3]-c.area[1]),4)
        row['landscape'] = s.landscape(root)
        row['panels'] = s.panel_shares(root)
        row['video'] = c.observed(row,'layoutFrame',c.ms(),0)
        return (abs(row['ratio']-16/9)<.025 and row['landscape']
                and row['video'] and c.same_row(row))

    def wake_round(row):
        recenter()
        before = intro_log()
        row['full'] = c.observed(row,'fullFrame',c.act(row,'ok'),0,full=True,limit=18)
        row['wakeOk'] = suspend(row,full=True)
        row['back'] = c.observed(row,'afterBack',c.act(row,'back'),0)
        row['noNewIntro'] = before == intro_log()
        return c.same_row(row) and all(row[x] for x in ('full','wakeOk','back','noNewIntro'))

    def rapid(row):
        recenter()
        for key in ('sports','direct','sports','direct'):
            c.act(row,key)
        row['zap'] = c.observed(row,'rapidZap',c.ms(),0)
        c.act(row,'ok')
        t = c.act(row,'back')
        row['back'] = c.observed(row,'rapidBack',t,0)
        row['audioTracks'] = audio()
        return c.same_row(row) and row['back'] and row['zap']

    def network(row):
        recenter()
        before = c.counts()
        s.adb('reverse','--remove','tcp:18472')
        try:
            c.act(row,'sports')
            time.sleep(4)
            row['noRequest'] = c.counts()[1]==before[1]
            _,sample = c.measure(c.screen(),c.area)
            row['outageFrame'] = sample
        finally:
            s.adb('reverse','tcp:18472','tcp:18472')
        row['autoResume'] = c.observed(row,'restored',c.ms(),1,limit=22)
        row['received'] = c.counts()[1]>before[1]
        return (row['noRequest'] and row['received'] and row['autoResume']
                and sample['marker'] is None and s.require_alive()==c.pid)

    def retry(row):
        recenter()
        row['sports'] = c.observed(row,'beforeLoss',c.act(row,'sports'),1)
        flag = c.out/'qa-withhold-direct'
        flag.touch()
        try:
            c.act(row,'direct')
            s.wait_labels(RETRY,timeout=45)
            row['failures'] = s.http_count('direct.ts',503)
            (proof/'retry-before.png').write_bytes(c.screen())
        finally:
            flag.unlink(missing_ok=True)
        start = c.counts()
        s.select(RETRY)
        row['recovered'] = c.observed(row,'retry',c.ms(),0)
        return (row['sports'] and row['failures'] and row['recovered']
                and c.counts()[0]>start[0] and c.counts()[1]==start[1])

    def favorite(row):
        recenter()
        s.select(('Ajouter aux favoris',))
        s.wait_labels(('Retirer des favoris',),timeout=15)
        (proof/'favorite-on.png').write_bytes(c.screen())
        recenter()
        root = s.wait_labels(('Retirer des favoris',),timeout=20)
        row['persistent'] = bool(s.matching(root,('Aperçu vidéo de Emotion QA Direct',)))
        s.select(('Retirer des favoris',))
        s.wait_labels(('Ajouter aux favoris',),timeout=15)
        (proof/'favorite-off.png').write_bytes(c.screen())
        return row['persistent']

    def search(row):
        recenter()
        s.select(('Recherche','Search'))
        root,_ = s.tree(compressed=False)
        fields = [n for n in root.iter('node') if n.get('class')=='android.widget.EditText' and s.bounds(n)]
        row['searchFields'] = len(fields)
        (proof/'search.png').write_bytes(c.screen())
        if not fields:
            return False
        if fields[0].get('focused')!='true':
            if c.tv:
                for _ in range(4):
                    s.key('KEYCODE_DPAD_UP')
                    root,_ = s.tree(compressed=False)
                    if any(n.get('class')=='android.widget.EditText' and n.get('focused')=='true'
                           for n in root.iter('node')):
                        break
            else:
                x,y=s.center(s.bounds(fields[0]))
                s.adb('shell','input','tap',str(x),str(y))
        s.adb('shell','input','text','Direct')
        root = s.wait_labels(('Emotion QA Direct',),timeout=15)
        (proof/'search-result.png').write_bytes(c.screen())
        row['foundDirect'] = bool(s.matching(root,('Emotion QA Direct',)))
        return row['foundDirect'] and not s.matching(root,('Emotion QA Sports',))

    def home(row):
        recenter()
        row['playing'] = c.observed(row,'channelsBefore',c.ms(),0)
        row['initialRequests'] = c.counts()
        row['initialAudioTracks'] = audio()
        s.adb('logcat','-c')
        s.select(HOME_ENTRY)
        labels = ('En direct · Emotion QA Direct','Live · Emotion QA Direct')
        s.wait_labels(labels,timeout=22)
        preview = ('Aperçu vidéo de Emotion QA Direct',)
        root = s.wait_labels(preview,timeout=12)
        rect = s.bounds(s.matching(root,preview)[0])
        row['card'] = rect
        initial_area = c.area
        try:
            c.area = rect
            row['motion'] = c.observed(row,'cardFrame',c.ms(),0)
        finally:
            c.area = initial_area
        row['audioTracks'] = audio()
        row['requests'] = c.counts()
        row['cardAspectRatio'] = round((rect[2]-rect[0])/(rect[3]-rect[1]),4)
        if c.tv:
            s.select(labels, activate=False)
            root = s.wait_labels(labels, timeout=10)
            row['cardFocused'] = any(n.get('focused')=='true' for n in s.matching(root,labels))
            (proof/'home-focus.png').write_bytes(c.screen())
            s.key('KEYCODE_DPAD_CENTER')
        else:
            s.select(labels)
        row['back'] = c.observed(row,'channelsAfter',c.ms(),0)
        row['afterRequests'] = c.counts()
        row['focusOK'] = c.same_row(row)
        row['noNewIntro'] = not intro_log()
        raw = s.adb('logcat','-d','-v','epoch','ExoPlayerImpl:I','*:S',check=False)
        row['playerEvents'] = re.findall(r'ExoPlayerImpl\s*:\s*(Init|Release)\s',raw)
        return (row['playing'] and row['motion'] and row['back'] and row['focusOK']
                and row['noNewIntro'] and row['audioTracks'] in (None,0,1)
                and abs(row['cardAspectRatio']-16/9)<.04 and (not c.tv or row['cardFocused'])
                and row['initialRequests']==row['requests']==row['afterRequests']
                and 'Init' not in row['playerEvents'])

    def playlist(row):
        # Use the alternate named two-channel fixture from make_test_media.sh.
        # Neither the editor nor the list picker is copied to proof/.
        from smoke import FLAKY_URL
        recenter()
        row['beforeGroup'] = bool(s.group_nodes(s.ready(),'Emotion QA Live'))
        (c.out/'flaky-source-release').write_text('release')
        s.select(HOME_ENTRY)
        s.select(MENU[4])
        s.select(('Add a playlist','Ajouter une liste','Ajouter une playlist'))
        root = s.wait_labels(('M3U URL','URL M3U'))
        fields = s.source_fields(root)
        s.activate_source_field(fields[0],'alternative-source')
        s.adb('shell','input','text',FLAKY_URL)
        s.key('KEYCODE_BACK')
        s.select(('Load my channels','Charger mes chaînes'))
        s.wait_labels(IMPORT_READY,timeout=60)
        s.select(('Close','Fermer'))
        root = s.ready()
        row['loaded'] = s.http_count('emotion-flaky.m3u',200)>0
        groups = s.group_nodes(root,'Emotion QA Reprise')
        row['channels'] = groups[0][2] if groups else 0
        if row['channels']!=2:
            return False
        s.select((groups[0][1],))
        line = s.channel_label('Emotion QA Reprise Direct')
        s.select((line,),activate=False)
        label = ('Aperçu vidéo de Emotion QA Reprise Direct',)
        root = s.wait_labels(label,timeout=20)
        initial_area = c.area
        try:
            c.area = s.bounds(s.matching(root,label)[0])
            row['video'] = c.observed(row,'newListVideo',c.ms(),0)
        finally:
            c.area = initial_area
        return row['loaded'] and row['video'] and row['beforeGroup']

    def empty_home(row):
        # The disposable emulator contains only this run's synthetic QA data.
        if (s.package!='com.manzilionellm.tvking.emotionreview3' or
                s.adb('shell','getprop','ro.kernel.qemu').strip()!='1' or
                not s.serial.startswith('emulator-')):
            return False
        if 'Success' not in s.adb('shell','pm','clear',s.package):
            return False
        s.launch()
        # A visible 'All channels · 0' is also an empty library.
        root = s.ready()
        counts = [count for _, _, count in s.group_nodes(root)]
        row['entryCounts'] = counts
        row['empty'] = not any(counts)
        (proof/'empty-channels.png').write_bytes(c.screen())
        labels = ('Ouvrir les chaînes','Open channels')
        s.select(HOME_ENTRY)
        s.wait_labels(labels,timeout=20)
        (proof/'empty-home.png').write_bytes(c.screen())
        s.select(labels)
        from smoke import ADD
        row['returned'] = bool(s.matching(s.ready(),ADD))
        return row['empty'] and row['returned']

    case('film',film)
    case('reducedMotion',reduced)
    case('layout',layout)
    for i in range(3):
        case('fullscreenWake'+str(i+1),wake_round)
    case('rapid',rapid)
    case('network',network)
    case('retry',retry)
    case('home',home)
    case('favorite',favorite)
    case('search',search)
    case('playlist',playlist)
    case('emptyHome',empty_home)
    c.save('done')
    return all(r['passed'] for r in checks.values())
