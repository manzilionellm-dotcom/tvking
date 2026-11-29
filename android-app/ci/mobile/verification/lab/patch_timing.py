from pathlib import Path
r=Path(__file__).parent
def patch(name,a,b):
 p=r/name;s=p.read_text();assert s.count(a)==1,(name,a,s.count(a));p.write_text(s.replace(a,b))
patch('cast_renderer.py','while data:=proc.stdout.read(188*14): self.wfile.write(data)','''with (owner.root/f"origin-{channel}-{ident}.ts").open('wb',buffering=0) as mirror:
                            while data:=proc.stdout.read(188*14):
                                self.wfile.write(data)
                                if mirror.tell()<65*1024*1024:mirror.write(data)''')
patch('single_rec.py','for requested in (10,):','for requested in (8,12,10):')
patch('single_rec.py','        button=target(stop);dispatch=now();click(button);end=now()', '''        from capture_record_timing import save_input
        try:
            copied=save_input(env,requested,'before-stop')
            emit('capture-for-timing',requested_s=requested,private_prefix_bytes=copied)
        except Exception as exc:emit('capture-for-timing',requested_s=requested,error=type(exc).__name__)
        button=target(stop);dispatch=now();click(button);end=now()''')
patch('single_rec.py',"            emit('public-file-analysis',row=row,aac_packet_proof=comparison,**m)",'''            emit('public-file-analysis',row=row,aac_packet_proof=comparison,**m)
            from capture_record_timing import inspect
            inspect(env,requested,row,letter)''')
p=r/'single_rec.py';s=p.read_text();p.write_text(s.split('    if created:\n')[0])
p=r/'one_session.sh';s=p.read_text();cut='record_phase media "$?"';p.write_text(s.split(cut)[0]+cut+'\n/usr/bin/python3 "$lab/one_install.py" after-media\ntest "$(find "$out" -name \'pts-*.json\' | wc -l)" -ge 1\n')
