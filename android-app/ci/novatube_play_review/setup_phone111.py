from pathlib import Path
p=Path('run_emulator.sh')
s=p.read_text().replace('pilot="$scripts/record_review.py"', 'pilot="$scripts/phone111.py"')
assert s.count('phone111.py')==1
s=s.replace('if [[ "$pkg" == com.sevenmotion.novatube.tv.lab.retour.rec || -n "$profile" ]]; then','if [[ "$pkg" == com.sevenmotion.novatube.tv ]]; then')
s=s.replace('wm size 1920x1080','wm size 1280x720').replace('wm density 320','wm density 240')
p.write_text(s)
p=Path('dlna_receiver.py')
s=p.read_text().replace('    class Handler(SimpleHTTPRequestHandler):',"""    lab_live = True

    class Handler(SimpleHTTPRequestHandler):""")
s=s.replace("""            relay_connection = receiver.process is not None
            receiver.event('media_connection_started', relay=relay_connection)""","""            ua=self.headers.get('User-Agent','')
            kind=('relay' if '7 MOTION Relay' in ua else 'probe' if 'Probe' in ua else
                  'native' if 'VLC/3.0.20 LibVLC/3.0.20' in ua else 'other')
            relay_connection = kind=='relay'
            cid=time.monotonic_ns()
            receiver.event('media_connection_started',kind=kind,cid=cid)""")
s=s.replace("                receiver.event('media_connection_closed', relay=relay_connection, bytes=sent)","""                pass
            finally:
                receiver.event('media_connection_closed',kind=kind,cid=cid,bytes=sent)""")
# event() a pour premier argument kind. Le champ client doit avoir un nom distinct.
s=s.replace('kind=kind,cid=cid','client=kind,cid=cid')
assert s.count('client=kind,cid=cid')==2
s=s.replace("            print(json.dumps(record), flush=True)","""            if kind in ('media_connection_started','media_connection_closed','first_real_frame_decoded','soap','device_description'):
                with (self.out / 'cast-trace.jsonl').open('a') as trace:
                    trace.write(json.dumps({k:v for k,v in record.items() if k in ('event','monotonic_ns','client','cid','action','bytes','frame')})+'\\n')
            print(json.dumps(record), flush=True)""")
compile(s,str(p),'exec')
p.write_text(s)
# Préparer le profil de test pour une utilisation avec notifications autorisées.
p=Path('run_emulator.sh')
s=p.read_text()
a='adb -s "$serial" install -r "$apk" > "$out/install.txt"'
assert s.count(a)==1
p.write_text(s.replace(a,a+'''
adb -s "$serial" shell settings put secure immersive_mode_confirmations confirmed
adb -s "$serial" shell pm grant "$pkg" android.permission.POST_NOTIFICATIONS
'''))
