"""Journaliser l'état des mires, sans changer l’application ni les délais."""
from pathlib import Path
src=Path(__file__).with_name('lab_scenario.py')
s=src.read_text()
s=s.replace("            thread.start()\n            yield evidence", """            def monitor():
                with (Path(sys.argv[1])/'mires.jsonl').open('w',buffering=1) as log:
                    t=CLOCK()
                    while not exiting.wait(2):
                        row={'elapsed_s': elapsed(t)}
                        for ch,enc in zip('AB',workers):
                            parts=sorted((folder/ch).glob('*.ts'))
                            row[ch]={'encoder_status':enc.poll(),'segments':len(parts),
                                'ts_index':max((int(re.search(r'[0-9]+',p.stem)[0]) for p in parts),default=None),
                                'served':len(evidence[ch])}
                        log.write(json.dumps(row)+chr(10))
            exiting=threading.Event()
            thread.start()
            follow=threading.Thread(target=monitor,daemon=True)
            follow.start()
            try:
                yield evidence
            finally:
                exiting.set()
                follow.join(timeout=3)""")
assert 'def monitor' in s
src.write_text(s)
