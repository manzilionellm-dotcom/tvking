"""Adapt the signed-APK 360p diagnostic for a balanced comparison on one running AVD."""
import sys
from pathlib import Path
path=Path(sys.argv[1])
source=path.read_text()
def once(old,new):
    global source
    if source.count(old)!=1:
        raise ValueError("unexpected protocol source: "+old[:90])
    source=source.replace(old,new)
once('def emit(task, **values):','''pair_context={}
def emit(task, **values):
    values={**pair_context, **values}''')
begin=source.index('    target=entry()\n    global start_index')
end=source.index('    from diagnostic_source import android_layers,display_console',begin)
source=source[:begin]+'''    global start_index
    paths={k:Path(os.environ['PAIR_'+k+'_APK']) for k in 'AB'}
    hashes={k:os.environ['PAIR_'+k+'_SHA'] for k in 'AB'}
    if hashes['A']==hashes['B']: raise ValueError('Two distinct signed files required')
    for k,path in paths.items():
        with path.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=hashes[k]:
                raise ValueError('APK digest does not match the official build')
'''+source[end:]
begin=source.index('    missed_open=False\n    for attempt in range(1,6):')
end=source.index('        source_records=[];console_records=[]',begin)
source=source[:begin]+'''    # ABBA BAAB ABBA: six trials per edition and the same average trial index.
    for attempt,edition in enumerate("ABBABAABABBA",start=1):
        pair_context.update(edition=edition,trial=attempt)
        # A freshly generated LAB key may differ. Install both from scratch in
        # the same disposable guest, with the fixture continuously serving.
        adb("uninstall",PACKAGE,timeout=90)
        adb("install",str(paths[edition]),timeout=120)
        isolate_app()
        digest=installed_digest(PACKAGE)
        if digest!=hashes[edition]:raise RuntimeError("Installed APK differs from the official file")
        emit("pair-installed",installed=digest)
        try:
            target=entry()
            start_index=int(re.search(r"\\bLAB(\\d{5})A\\b",caption(target),re.I)[1])
            ready_pid=adb("shell","pidof",PACKAGE).strip()
        except (TimeoutError,RuntimeError,ET.ParseError) as exc:
            emit("pair-setup-failure",error=type(exc).__name__)
            continue
'''+source[end:]
once('            observation=optical("A",start,45)', '''            observation=optical("A",start,45)
            late=None
            if not observation.get('ok'):
                # Keep the original 45 s verdict and look for first motion
                # through 70 s from the gesture on the same untouched stream.
                late=optical("A",start,70)''')
once('attempt=attempt,optical=observation,console=console_records,source_frames=source_records,',
     'attempt=attempt,optical=observation,late=late,console=console_records,source_frames=source_records,')
once('            end=now()\n            stop.set()', """            end=now()
            # The independent ffmpeg probe samples every four seconds. A quick
            # success must not fail merely because capture stopped too soon.
            # Keep its corroboration separate from the optical timing already fixed above.
            if observation['ok']:
                grace=min(end+8,start+45)
                def distinct(items,key):
                    return len({r[key][1] for r in items if r.get(key) and r[key][0]=='A'})
                while now()<grace and (distinct(source_records,'optical')<2 or distinct(console_records,'marker')<2):
                    time.sleep(.1)
            stop.set()""")
once("            missed_open |= not observation['ok']\n",'')
once('        if attempt >= 3 and missed_open:\n            break\n','')
begin=source.index('    rows=[json.loads(l) for l in dest.read_text().splitlines()]',source.index('def player_cycles():'))
end=source.index('\n\ndef run_task(',begin)
source=source[:begin]+'''    pair_context.clear()
    rows=[json.loads(l) for l in dest.read_text().splitlines()]
    verdict={}
    for edition in 'AB':
        trials=[row for row in rows if row['task']=='lecture-double-capture' and row.get('edition')==edition]
        def advancing(records,key):
            return len({r[key][1] for r in records if r.get(key) and r[key][0]=='A'})>=2
        measured=[r for r in trials if r['same_pid'] and r['independent_http_ok']>0 and advancing(r['source_frames'],'optical')]
        clear=[r for r in measured if r['optical']['ok'] and r['optical']['advancing_ms']<=45000]
        corroborated=[r for r in clear if advancing(r['console'],'marker')]
        verdict[edition]=dict(openings=len(trials),valid_source_trials=len(measured),
                              moving_within_45s=len(clear),second_display_corroborated=len(corroborated),
                              late_moving=sum(any(o and o['ok'] and 45000<o['advancing_ms']<=70000 for o in (r['optical'],r.get('late'))) for r in measured))
    paired=all(v['openings']==v['valid_source_trials']==6 for v in verdict.values())
    emit('pair-result',**verdict,paired=paired)
    if not paired or verdict['B']['moving_within_45s']!=6:
        raise RuntimeError('Comparison incomplete or successor lacks motion within 45 seconds')
'''+source[end:]
once("        diag_clock=clocks()", """        # Timing the two screen counters uses the host monotonic clock. ADB
        # device clock correlation is only needed for optional Media3 events.
        diag_clock=safe_observation(clocks,{}) or safe_observation(clocks,{})
        if not diag_clock:
            emit('diagnostic-clock-unavailable',attempt=attempt)""")
source=source.replace("except (TimeoutError,RuntimeError,ET.ParseError) as e:", "except (TimeoutError,RuntimeError,ET.ParseError,subprocess.SubprocessError) as e:")
source=source.replace("except (TimeoutError,RuntimeError,ET.ParseError) as exc:", "except (TimeoutError,RuntimeError,ET.ParseError,subprocess.SubprocessError) as exc:")
once('self-authored 1080p16 HLS, A=440 Hz, B=880 Hz','self-authored 360p16 HLS, A=440 Hz, B=880 Hz')
path.write_text(source)
