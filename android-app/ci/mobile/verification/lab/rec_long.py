"""Observe app-private recording and Android publication during a genuine REC session."""
import hashlib
import os
import re
import subprocess
import selectors
import time
from pathlib import Path

def run(env):
    adb,tap,now,emit=(env[x] for x in ('adb','tap','now','emit'))
    condition = os.environ['SEVEN_REC_CONDITION']
    if condition not in ('notification-denied', 'storage-denied', 'interrupted', 'low-space'):
        raise ValueError('Unknown recording condition')
    from public_store import visible as public
    control=env['rec_control']
    pkg=env['PACKAGE'];db='/data/user/0/'+pkg+'/app_flutter/tv_king.db'
    stop=r"(?im)^\s*(?:STOP|Arrêter|REC\s*·\s*(?:tap to stop|appuie pour arrêter))\s*$"
    def cmd(*args):
        p=subprocess.run(['adb','shell',*args],capture_output=True,text=True,timeout=12)
        return p.stdout.strip() if p.returncode==0 else ''
    def rows():
        return [line.split(',') for line in cmd('/data/local/tmp/seven-rec-rows',db).splitlines() if re.match(r'^\d+,',line)]
    def state(stage,started):
        listing=cmd("find /sdcard/Android/data/"+pkg+"/files/Recordings /data/user/0/"+pkg+"/app_flutter/Recordings '/sdcard/Movies/7 MOTION' -type f -exec stat -c '%n %s' {} \\; 2>/dev/null; true")
        sizes=[]
        for line in listing.splitlines():
            try:name,n=line.rsplit(' ',1);n=int(n)
            except ValueError:continue
            sizes.append(dict(scope='public-files' if '/Movies/' in name else 'private',file=hashlib.sha256(Path(name).name.encode()).hexdigest()[:10],extension=Path(name).suffix.lstrip('.')[:8],bytes=n))
        service=cmd('dumpsys','activity','services',pkg)
        records=rows()
        emit('rec-forensic',phase=stage,elapsed_s=round(now()-started,2),pid=cmd('pidof',pkg),
             rec_service='RecordingForegroundService' in service or 'RecForegroundService' in service or 'RecordingCaptureService' in service,
             foreground='isForeground=true' in service,rows=records,files=sizes,published=sorted(public()),
             fixture_A_last15=sum(e['source']=='A' and not e['independent'] and e['t']>now()-15 for e in env['fixture'].events))
    def log_signatures():
        data=adb('logcat','-d','-v','brief','*:W',timeout=30)
        terms=['ENOSPC','No space left','FATAL EXCEPTION','OutOfMemory','Permission Denial','FFmpegKit','MediaMuxer','remux','MediaProvider','GalleryExporter','RecForeground']
        return {word:sum(word.lower() in l.lower() for l in data.splitlines()) for word in terms}
    from ui_state import click,focus_channel,curated_state,attach
    from labui import launch,clear_playback_intros
    # REC has a separate native download and is itself the action under test; standalone optical
    # capture is allowed to fail without concealing the observed REC state or the public MP4.
    dbpath='/data/user/0/'+pkg+'/app_flutter/tv_king.db'
    env['reset']()
    from ui_state import wait_for_schema
    wait_for_schema(dbpath)
    def storage_state():
        import socket
        with socket.create_connection(('127.0.0.1',18431),3) as connection:
            connection.settimeout(6)
            connection.sendall(b'LEGACY_STORAGE_PERMISSION\n')
            state=connection.recv(96).decode().strip()
        if state not in ('GRANTED','DENIED'):
            raise RuntimeError('Android PackageManager unavailable for the LAB permission')
        return state

    if condition == 'storage-denied':
        adb('shell','pm','grant',pkg,'android.permission.WRITE_EXTERNAL_STORAGE')
        first_grant=storage_state()
        emit('legacy-storage-initial',granted=first_grant=='GRANTED')
        if first_grant != 'GRANTED':
            raise RuntimeError('PackageManager did not grant the original recording access')
    if condition == 'notification-denied':
        permission = 'android.permission.POST_NOTIFICATIONS'
        adb('shell', 'pm', 'revoke', env['PACKAGE'], permission)
        adb('shell', 'pm', 'set-permission-flags', env['PACKAGE'], permission, 'user-set', 'user-fixed')
    adb('shell','am','force-stop',pkg);adb('shell','/data/local/tmp/seven-seed-video',dbpath,'8')
    uid=adb('shell','stat','-c','%u',dbpath);assert uid.isdigit() and int(uid)>=10000
    adb('shell',f'chown {uid}:{uid} {dbpath}*')
    from ui_state import attach
    for attempt in range(3):
        launch()
        deadline = now() + 12
        while now() < deadline and not attach():
            time.sleep(.35)
        if attach():
            break
    else:
        raise RuntimeError('No application window after recording fixture setup')
    def dismiss_known_system_dialog():
        from labui import tree, label
        current = list(tree().iter('node'))
        system = [n for n in current if n.get('package') == 'android']
        message = '|'.join(label(n) for n in system)
        if not re.search(r"(?:Pixel Launcher|Permission controller|System UI|Process system).{0,8}(?:isn.t|is not) responding", message, re.I):
            return
        action = next((n for n in system if n.get('resource-id','').endswith('/aerr_close') or label(n).strip().lower()=='close app'), None)
        if action is not None:
            emit('system-dialog',outside_player=True,action='dismiss identified Android system process')
            tap(action)
            time.sleep(.6)
            launch()
    def open_live_channel():
        try:
            dismiss_known_system_dialog()
        except (ValueError,OSError,subprocess.SubprocessError):
            pass
        try:focus_channel()
        except TimeoutError:
            from labui import open_fixture_group
            try:
                click(open_fixture_group('LABGROUP000',r'LAB00000A'))
            except TimeoutError:
                from ui_state import candidate
                from labui import set_field, fields, ime_shown
                # Recherche par nom dans l'interface quand l'accueil diffère selon
                # le premier classement des huit chaînes fraîchement indexées.
                if not attach():
                    launch()
                search=None
                for retry in range(3):
                    try:
                        search=candidate(r'(?i)^(Search|Recherche|Rechercher)$',12)
                        break
                    except TimeoutError:
                        dismiss_known_system_dialog()
                        launch()
                if search is None:
                    raise TimeoutError('Search control unavailable after three launches')
                click(search)
                entry=fields(minimum=1,timeout=12)[0]
                set_field(entry,'LAB00000A')
                if ime_shown():adb('shell','input','keyevent','KEYCODE_BACK')
                for pattern in (r'(?im)^LAB00000A$',r'(?im)LAB00000A'):
                    try:
                        row=candidate(pattern,9)
                        if row.get('class')=='android.widget.EditText':continue
                        click(row);break
                    except TimeoutError:continue
                else:raise TimeoutError('exact fixture unavailable in global search')
    open_live_channel()
    from labui import permit_cellular
    clear_playback_intros(4);permit_cellular(.7)
    try:first=env['optical']('A',now(),12)
    except Exception as ex:first={'observed':False,'error':type(ex).__name__}
    emit('rec-independent-phone',optical=first)
    def target(pattern):
        from rec_ui import locate as optical_button
        from labui import permit_cellular
        for attempt in range(3):
            if attempt == 1 or attempt == 2:
                try:permit_cellular(.6);n=optical_button(pattern)
                except (OSError,subprocess.SubprocessError):n=None
                if n is not None:
                    emit('rec-visible-button',method='actual rendered word, OCR',action='stop' if pattern==stop else 'start')
                    return n
            try:return control(pattern)
            except (TimeoutError,subprocess.TimeoutExpired):
                clear_playback_intros(1)
                try:
                    if pattern==stop or any(record[2]=='0' for record in rows()):continue
                    from ui_state import candidate
                    x=candidate(r'(?im)^Lab00000A$',1);click(x)
                except TimeoutError:pass
        emit('rec-controls-missing',ui=curated_state())
        if pattern != stop and not any(record[2]=='0' for record in rows()):
            # Some Homes leave a partially occluded horizontal card. Re-enter via the
            # vertically presented category and pass the normal player guidance.
            adb('shell','am','force-stop',pkg);launch();time.sleep(1)
            from labui import open_fixture_group,hit_visible
            open_live_channel()
            clear_playback_intros(4)
            for again in range(3):
                node=optical_button(pattern)
                if node is not None:
                    return node
                try:
                    return control(pattern)
                except (TimeoutError,subprocess.TimeoutExpired):
                    continue
            raise TimeoutError('Full-screen REC was not observed after reopening the channel')
        raise TimeoutError('REC control unavailable after user route')

    before=public();created={}
    for requested in (8, 12):
        if condition == 'low-space' and requested == 12:
            import shutil, tempfile
            if len(created) != 1:
                raise RuntimeError('A previous public recording is required')
            before_fault=public()
            old_size=int(adb('shell','df','-k','/data').splitlines()[-1].split()[-3])*1024
            reserve_bytes=max(0,old_size-420*1024*1024)
            if reserve_bytes==0 or shutil.disk_usage(tempfile.gettempdir()).free < reserve_bytes+1536*1024*1024:
                raise RuntimeError('Cannot stage exact storage pressure on this disposable AVD')
            reserve=adb('shell','mktemp','/data/local/tmp/seven-film-space.XXXXXX')
            if not re.fullmatch(r'/data/local/tmp/seven-film-space\.[A-Za-z0-9]+',reserve):
                raise RuntimeError('Unexpected reservation path')
            try:
                adb('shell','fallocate','-l',str(reserve_bytes),reserve,timeout=75)
                available=int(adb('shell','df','-k','/data').splitlines()[-1].split()[-3])*1024
                if available >= 500*1024*1024:
                    raise RuntimeError('Insufficient-space condition not present')
                node=target(r'(?im)^\s*REC\s*$')
                marker=now()
                click(node)
                from labui import tree, label
                alert=False
                until=now()+26
                while now()<until:
                    try:
                        alert=alert or any(re.search(r'(?:insufficient|not enough|manque de place|espace insuffisant|stockage.*insuffisant)',label(n),re.I) for n in tree().iter('node'))
                    except (OSError,ValueError,subprocess.SubprocessError):
                        pass
                    time.sleep(.3)
                emit('low-space-result',available_bytes=available,previous_publications=len(created),public_additions=len(public()-before_fault),user_warning=alert,observed_s=round(now()-marker,3))
            finally:
                adb('shell','rm','-f',reserve)
            continue
        if condition == 'storage-denied' and requested == 12:
            permission='android.permission.WRITE_EXTERNAL_STORAGE'
            adb('shell','pm','revoke',pkg,permission)
            adb('shell','pm','set-permission-flags',pkg,permission,'user-set','user-fixed')
            is_denied=storage_state()=='DENIED'
            emit('legacy-storage-before-rec',granted=not is_denied,previous_publications=len(created))
            if not is_denied or len(created)!=1:
                raise RuntimeError('Legacy storage fault precondition failed')
            launch()
            open_live_channel()
            clear_playback_intros(3)
        if condition == 'notification-denied':
            state_text = adb('shell', 'dumpsys', 'package', pkg)
            is_denied = 'android.permission.POST_NOTIFICATIONS: granted=false' in state_text
            emit('permission-before-rec', requested_s=requested, granted=not is_denied)
            if not is_denied:
                raise RuntimeError('Notification denial was not confirmed before recording')
        state('before-'+str(requested),now())
        control_node=target(r"(?im)^\s*REC\s*$");start=now();click(control_node)
        # The true REC button has just been touched. Check the application's current recording
        # plus its foreground capture service even if the four-second toolbar has auto-hidden.
        confirmed=None;limit=start+5
        while now()<limit:
            active_record=any(record[2]=='0' for record in rows())
            running=cmd('dumpsys','activity','services',pkg)
            if active_record and ('RecordingForegroundService' in running or 'RecForegroundService' in running or 'RecordingCaptureService' in running):
                confirmed='active database row and recording foreground service';break
            time.sleep(.2)
        if confirmed is None:
            target(stop);confirmed='visible STOP control'
        emit('rec-action',action='start-confirmed',requested_s=requested,confirmation=confirmed,confirmation_ms=round(1000*(now()-start)))
        next_sample=start
        while now()<start+requested:
            if now()>=next_sample:
                state('recording-'+str(requested),start);next_sample+=30
            time.sleep(max(0,min(.25,start+requested-now())))
        button = target(stop)
        watcher = None
        if condition == 'interrupted' and requested == 12:
            # Le programme existant vérifie le nom exact du processus isolé. Il
            # attend la création de son fichier .partial, propre à la sauvegarde.
            package_pid = adb('shell', 'pidof', pkg).strip()
            if not package_pid.isdigit():
                raise RuntimeError('Single application PID required')
            directory = f'/storage/emulated/0/Android/data/{pkg}/files/Recordings'
            watcher = subprocess.Popen(
                ['adb', 'shell', '/data/local/tmp/seven-rec-interrupt', package_pid, directory],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            )
            with selectors.DefaultSelector() as selector:
                selector.register(watcher.stdout, selectors.EVENT_READ)
                armed = bool(selector.select(8)) and watcher.stdout.readline().strip() == 'armed'
            emit('fault-watcher', armed=armed, previous_publications=len(created))
            if not armed:
                watcher.terminate()
                raise RuntimeError('Recording staging file could not be watched')
        dispatch = now()
        click(button)
        end = now()
        if watcher is not None:
            try:
                text, _ = watcher.communicate(timeout=36)
                injected = 'interrupted-on-staging-create' in text
            except subprocess.TimeoutExpired:
                watcher.terminate()
                watcher.wait(timeout=5)
                injected = False
            emit('interruption-verified', at_partial_create=injected, previous_publications=len(created))
            if injected:
                env['launch']()

        emit('rec-action',action='stop-touched',requested_s=requested,wall_s=round(end-start,3),stop_dispatch_ms=round(1000*(end-dispatch)))
        last_absent=dispatch;added=set();deadline=end+(330 if requested==600 else 120);next_sample=end
        while now()<deadline:
            query_started=now();added=public()-before
            if added:break
            last_absent=query_started
            if now()>=next_sample:
                state('publishing-'+str(requested),end);next_sample+=12
            time.sleep(.4)
        delay=now()-end
        state('published-or-deadline-'+str(requested),end)
        emit('REC',requested_s=requested,public_items=len(added),stop_to_mediastore_s=round(delay,3),
             stop_dispatch_to_first_public_observation_s=round(end+delay-dispatch,3) if added else None,
             observed_publication_interval_s=[round(last_absent-dispatch,3),round(end+delay-dispatch,3)] if added else None,
             note='actual public rows, never counted pending or private files')
        before|=added
        for row in sorted(added):
            m=env['media_file'](row,requested);created[row]=(m['sha256'],requested)
            from aac_proof import cyclic_source
            comparison=cyclic_source(env['source_dir']/'A.mp4',env['source_dir']/f'saved-{row}.mp4')
            emit('public-file-analysis',row=row,aac_packet_proof=comparison,**m)
        if not added:emit('diagnostic-log-counts',counters=log_signatures())
    if created:
        import recording_reopen
        from inspect import signature
        emit('reboot-helper',available=bool(signature(recording_reopen.reopen)) if hasattr(recording_reopen,'reopen') else False)
        adb('reboot');subprocess.run(['adb','wait-for-device'],check=True,timeout=120)
        limit=now()+110
        while now()<limit:
            if cmd('getprop','sys.boot_completed')=='1':break
            time.sleep(1)
        adb('shell','input','keyevent','KEYCODE_WAKEUP');adb('shell','wm','dismiss-keyguard')
        for row,(expected,requested) in created.items():
            uri=f'content://media/external/video/media/{row}'
            # First unlock can precede MediaStore's readiness. Check row, stat, read twice if needed.
            digest=None;length=0;attempts=[];limit=now()+65
            while now()<limit:
                try:
                    rowinfo=cmd('content','query','--uri',uri,'--projection','_size')
                    qs=re.search(r'_size=(\d+)',rowinfo)
                    if not qs:time.sleep(.7);continue
                    expected_bytes=int(qs[1])
                    p=subprocess.Popen(['adb','exec-out','content','read','--uri',uri],stdout=subprocess.PIPE)
                    h=hashlib.sha256();length=0
                    with p.stdout as stream:
                        while chunk:=stream.read(262144):h.update(chunk);length+=len(chunk)
                    rc=p.wait(timeout=25);digest=h.hexdigest();attempts.append([length,expected_bytes,rc])
                    if rc==0 and length==expected_bytes and digest==expected:break
                except (ValueError,OSError,subprocess.SubprocessError):pass
                time.sleep(.65)
            from gallery_reopen_qa import public_view
            optical=public_view(row, env['out'])
            emit('device-reboot-play',row=row,requested_s=requested,sha256=digest,matched=digest==expected,read_checks=attempts,viewer_advancing=optical)

        state('after-reboot',now())
