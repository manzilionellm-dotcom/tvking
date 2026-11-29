"""Run up to five genuine HLS cold opens after a single installation and database setup."""
from pathlib import Path
import sys
p=Path(sys.argv[1])
s=p.read_text()
def once(a,b):
    global s
    if s.count(a)!=1:raise ValueError('unexpected benchmark source '+a[:60])
    s=s.replace(a,b)
start=s.index('    target=entry()\n    global start_index')
end=s.index('        source_records=[];console_records=[]',start)
s=s[:start]+'''    global start_index,trial_frames
    from diagnostic_source import android_layers,display_console
    from visible_channel import pick
    # Create the two named channels once on the fresh emulator. No process or
    # activity deep link starts the player: only the tap on the visible A row.
    reset()
    db="/data/user/0/"+PACKAGE+"/app_flutter/tv_king.db"
    def read_counts():
        result=subprocess.run(['adb','shell','/data/local/tmp/seven-catalog-read',db],capture_output=True,text=True,timeout=8)
        return result.stdout.strip() if result.returncode==0 else ''
    # A nonempty SQLite file can exist before app schema migrations finish.
    # Wait for actual readable playlist and channel tables on two probes.
    stable_since=None;schema_ready=False
    until=now()+90
    while now()<until:
        if safe_observation(read_counts,'')=='0,0':
            if stable_since is None:stable_since=now()
            if now()-stable_since>=2.0:schema_ready=True;break
        else:stable_since=None
        time.sleep(.45)
    rc=None
    if schema_ready:
        adb("shell","am","force-stop",PACKAGE)
        result=subprocess.run(['adb','shell','/data/local/tmp/seven-seed-video',db,'2'],capture_output=True,text=True,timeout=18)
        rc=result.returncode
        if rc==0:
            uid=adb("shell","stat","-c","%u",db).strip()
            if not uid.isdigit() or int(uid)<10000:raise RuntimeError("Unexpected database owner")
            adb("shell",f"chown {uid}:{uid} {db}*")
    counts=safe_observation(read_counts,'')
    emit("single-fixture-setup",initial_schema_ready=schema_ready,seed_exit=rc,counts=counts)
    if counts!='2,2':
        # One fallback before the first timed action. The original normal
        # fixture import can submit the two-row list through the app's UI.
        for prepare_attempt in range(2):
            try:import_list(2)
            except (ET.ParseError,RuntimeError,TimeoutError,subprocess.SubprocessError) as exc:
                emit("single-fixture-fallback",attempt=prepare_attempt+1,error=type(exc).__name__,reason=str(exc)[:170] if isinstance(exc,(TimeoutError,RuntimeError)) else '')
            counts=safe_observation(read_counts,'')
            if counts=='2,2':break
        if counts!='2,2':raise RuntimeError("Could not prepare a two-channel catalogue before any gesture")
    digest=installed_digest(PACKAGE,os.environ['SEVEN_HLS_APK'],apk.stat().st_size)
    if digest!=os.environ['SEVEN_HLS_APK']:raise RuntimeError("Wrong installed app file")
    emit("single-apk",installed=digest,rows=counts)
    calibration=calibrate_source(fixture.root)
    emit("dim-reference",levels=.12,calibration=calibration)
    if not all(r['matched'] for r in calibration): raise RuntimeError("Source calibration failed")
    missed_open=False;measured=0
    for attempt in range(1,6):
        adb('shell','am','force-stop',PACKAGE)
        before=subprocess.run(['adb','shell','pidof',PACKAGE],capture_output=True,text=True,timeout=8)
        if before.returncode not in (0,1) or before.stdout.strip():raise RuntimeError('Cold process stop not verified')
        launch()
        target=None
        # Whole app RGB and accessibility witnesses are both available. Never
        # tap a guessed position. Record failures as unmeasured preparations.
        for search in range(2):
            try:
                target=open_fixture_group('LABGROUP000',r'LAB00000A')
            except (ET.ParseError,RuntimeError,TimeoutError,ValueError,subprocess.SubprocessError):
                target=safe_observation(lambda:pick(emit))
            if target is not None:break
            time.sleep(.35)
        if target is None:
            emit('single-setup',trial=attempt,success=False,state=visible_state(),focus=focus());continue
        title_match=re.search(r"\\bLAB00000A\\b",caption(target),re.I)
        if not title_match:raise RuntimeError("The chosen channel is not A")
        start_index=0
        ready_pid=adb('shell','pidof',PACKAGE).strip()
        if not ready_pid.isdecimal():raise RuntimeError("No live UI process before A tap")
        emit('pair-installed',edition='B',trial=attempt,installed=digest)
        emit('single-setup',trial=attempt,success=True,cold_verified=True,entry=0,focus=focus())
'''+s[end:]
once('        diag_clock=clocks()','        diag_clock=safe_observation(clocks,{}) or safe_observation(clocks,{})')
once('            observation=optical("A",start,45)','''            observation=optical("A",start,45)
            late=None
            def capture_evidence(label):
                try:
                    # Preserve the central surface after the 45/70s sample and
                    # before any subsequent UI operation. The content is synthetic.
                    image=screenshot()
                    w,h=image.size
                    image.crop((w//4,h//3,3*w//4,2*h//3)).resize((320,180)).save(out/f'after-{label}-{attempt}.png')
                except (OSError,ValueError,RuntimeError,MissingCapture,subprocess.SubprocessError):pass
            if not observation['ok']:
                capture_evidence('45s')
                late=optical("A",start,70)
                if not late['ok']:capture_evidence('70s')''')
once('            end=now()\n            stop.set()', '''            end=now()
            if observation['ok']:
                until=min(end+8,start+45)
                while now()<until:
                    samples={m['marker'][1] for m in console_records if m.get('marker') and m['marker'][0]=='A'}
                    frames={m['optical'][1] for m in source_records if m.get('optical') and m['optical'][0]=='A'}
                    if len(samples)>=2 and len(frames)>=2:break
                    time.sleep(.15)
            stop.set()''')
once('emit("diagnostic-ouverture",attempt=attempt','emit("diagnostic-ouverture",edition="B",trial=attempt,attempt=attempt')
once('emit("lecture-double-capture",attempt=attempt,optical=observation,','emit("lecture-double-capture",edition="B",trial=attempt,attempt=attempt,optical=observation,late=late,')
once("            missed_open |= not observation['ok']","            measured+=1;missed_open |= not observation['ok'] or observation['advancing_ms']>45000")
once('        if attempt >= 3 and missed_open:','        if measured >= 3 and missed_open:')
once('self-authored 1080p16 HLS','self-authored 360p16 HLS')
once('    adb("install","-r",str(apk),timeout=120); isolate_app()','    isolate_app()')
once('    installed_sha=installed_digest(PACKAGE)\n','    installed_sha=installed_digest(PACKAGE,os.environ[\'SEVEN_HLS_APK\'],apk.stat().st_size)\n')
p.write_text(s)
