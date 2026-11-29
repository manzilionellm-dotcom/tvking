"""Use one authenticated .18 on a new guest. Retain the paired protocol's player and probes."""
import sys
from pathlib import Path

p=Path(sys.argv[1])
s=p.read_text()
def change(old,new):
    global s
    assert s.count(old)==1,old[:90]
    s=s.replace(old,new)
change("for k in 'AB'","for k in 'B'") if s.count("for k in 'AB'")==1 else None
s=s.replace("for k in 'AB'}","for k in 'B'}")
change("    if hashes['A']==hashes['B']: raise ValueError('Two distinct signed files required')","    assert 'A' not in hashes and len(hashes)==1")
change('enumerate("ABBABAABABBA",start=1)','enumerate("B",start=1)')
change('        adb("uninstall",PACKAGE,timeout=90)\n        adb("install",str(paths[edition]),timeout=120)','        # The disposable guest has just installed this same exact .18 once via device.sh.')
change('    adb("install","-r",str(apk),timeout=120); isolate_app()','    isolate_app()')
# The harness authenticated base.apk before importing the test list.
change('            gesture_done=now()', '''            gesture_done=now()
            def focus_class(raw):
                def category(value):
                    v=str(value).lower()
                    if "tvking.lab/" in v:return "LAB"
                    if "launcher" in v or "quickstep" in v:return "launcher"
                    if "permissioncontroller" in v or "systemui" in v or "android/" in v:return "system"
                    return "other" if value else "unknown"
                return {key:category(value) for key,value in raw.items()}
            selection_match=re.search(r"\\bLAB(\\d{5})A\\b",caption(target),re.I)
            checkpoint={"installed_sha256":digest,"expected_programme":"A","actual_row_identified":bool(selection_match),
                        "dispatch":"accessibility" if semantic else "coordinate","dispatch_done_ms":round((gesture_done-start)*1000),
                        "before":focus_class(initial_focus)}
            temp=out/"gesture.part"
            temp.write_text(json.dumps(checkpoint))
            temp.replace(out/"gesture.json")
            def sample_foreground():
                while not stop.is_set():
                    raw=safe_observation(focus,{})
                    with (out/"window-classes.jsonl").open("a") as windowlog:
                        windowlog.write(json.dumps({"ms":round(1000*(now()-start)),"focus":focus_class(raw)})+"\\n")
                    if stop.wait(5):break
            threading.Thread(target=sample_foreground,daemon=True).start()''')
a=s.index('    for edition in \'AB\':',s.index('    pair_context.clear()'))
b=s.index('\n\ndef run_task(',a)
s=s[:a]+'''    # One trial on this guest. A missing action is retained as untested.
    opened=[r for r in rows if r.get("task")=="lecture-double-capture"]
    if len(opened)!=1:raise RuntimeError("No completed first-live observation")
'''+s[b:]
compile(s,str(p),'exec')
p.write_text(s)
