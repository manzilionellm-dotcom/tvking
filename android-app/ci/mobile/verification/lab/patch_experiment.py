from pathlib import Path
r=Path(__file__).parent
p=r/'single_rec.py';s=p.read_text()
start=s.index('    if verified:zap(env)');end=s.index('    before=public();created={}',start)
s=s[:start]+'''    from hls_fingerprint import exercise
    session_event('original-entry-result',confirmed_moving_A=verified,selected_row=selected is not None)
    if not verified and not any(e.get('source')=='A' and not e.get('independent') and e.get('status')==200 for e in env['fixture'].events):
        session_event('diagnostic-precondition-missing')
        return
    return exercise(env)
'''+s[end:];p.write_text(s[:s.index('    before=public();created={}')])
p=r/'media_fixture.py';s=p.read_text();old="event_meta={'method':'GET' if send_body else 'HEAD'}";assert s.count(old)==1
s=s.replace(old,old+'''
                    agent=self.headers.get('User-Agent','')
                    event_meta['agent']=next((a for a in ('ExoPlayer','AndroidXMedia3','Dart','VLC','okhttp','Lavf') if a.lower() in agent.lower()),'unclassified')
                    rng=self.headers.get('Range','')
                    event_meta['range_class']='one-byte' if rng=='bytes=0-0' else 'full-or-open-range' if rng in ('','bytes=0-') else 'bounded'
                    if media and media[2].endswith('.ts'):sequence=int(media[2].split('.')[0])''')
p.write_text(s)
p=r/'one_session.sh';s=p.read_text();pivot='record_phase media "$?"';s=s.split(pivot)[0]+pivot+'''
/usr/bin/python3 "$lab/one_install.py" after-media
test -s "$out/gesture-legacy-physical.json" && test -s "$out/gesture-corrected-logical.json"
''';p.write_text(s)
