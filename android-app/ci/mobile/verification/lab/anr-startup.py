"""Replay the official home gesture until the first ART trace or completion of 30+30."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from first_anr import Watch

lab=Path(__file__).parent
def module(n):
    spec=importlib.util.spec_from_file_location(n,lab/(n+'.py'))
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
startup=module('startup-stable')
old,new,target=map(Path,sys.argv[1:4])
kind=os.environ['SEVEN_TRACE_CASE']
identity=None
up=kind=='fourteen-upgrade'
if up:
    before=startup.install(old,startup.LAB,fresh=True)
    startup.fixture_db('seed',before)
    identity=startup.install(new,startup.LAB,fresh=False)
    startup.fixture_db('verify',identity)
else:
    identity=startup.install(new,startup.LAB,fresh=True)
(target/'installed.json').write_text(json.dumps(identity,indent=2)+'\n')
watch=Watch(target,identity)
rows=[]
try:
    for i in range(1,31):
        for mode in ('cold','warm'):
            row=startup.one(kind,identity,'favorites' if up else 'm3u',mode,i,'upgrade' if up else 'fresh')
            rows.append(row)
            with (target/'startup-trials.jsonl').open('a') as f:print(json.dumps(row),file=f)
            startup.save(target,rows,{kind:identity})
            if watch.started.is_set():break
        if watch.started.is_set():break
finally:
    watch.finish()
(target/'anr-capture-summary.json').write_text(json.dumps({'sha256':identity['sha256'],'trials':len(rows),
    'captured':watch.done.is_set(),'diagnostic_only':True,'mode':kind},indent=2)+'\n')
