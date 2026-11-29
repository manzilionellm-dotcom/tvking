"""Preserve the fixture while updating Android in place, then measure 30 cold/warm pairs."""
from pathlib import Path
import importlib.util
import json
import re
import sys
import xml.etree.ElementTree as ET
from upgrade_data import PREF_KEY, PREFIX

LAB='com.manzilionellm.tvking.lab'
before,after,root=map(Path,sys.argv[1:])
spec=importlib.util.spec_from_file_location('startup_stable',Path(__file__).with_name('startup-stable.py'))
startup=importlib.util.module_from_spec(spec);spec.loader.exec_module(startup)


def read_data():
    directory='/data/user/0/'+LAB
    records=startup.adb('shell','/data/local/tmp/seven-lab-compat','verify',directory+'/app_flutter/tv_king.db')
    result=startup.adb('shell','cat',directory+'/shared_prefs/FlutterSharedPreferences.xml')
    item=ET.fromstring(result).find(f"string[@name='{PREF_KEY}']")
    entries=[] if item is None else [json.loads(x) for x in json.loads(item.text.removeprefix(PREFIX))]
    position=next((v.get('positionMs') for v in entries if v.get('key')=='lab.film'),None)
    return dict(playlist_channel_favorite_counts=records,film_position_ms=position,ok=records=='1,1,1' and position==73000)


def install_evidence():
    package=startup.adb('shell','dumpsys','package',LAB)
    uid=re.search(r'\b(?:userId|appId)=(\d+)',package)
    first=re.search(r'\bfirstInstallTime=([^\n]+)',package)
    return dict(uid=uid[1] if uid else None,first_install=first[1].strip() if first else None)


source=startup.install(before,LAB,fresh=True)
startup.fixture_db('seed',source)
initial=install_evidence()
if not all(initial.values()) or not read_data()['ok']:
    raise ValueError('Unable to verify the seeded, installed reference')
failed=False
for edition in ('before','after'):
    dest=root/edition;dest.mkdir(exist_ok=True)
    boot=startup.adb('shell','cat','/proc/sys/kernel/random/boot_id')
    (dest/'boot-id.txt').write_text(boot.strip()+'\n')
    if boot.strip()!=(root/'boot-id.txt').read_text().strip():raise ValueError('Android boot changed')
    identity=source if edition=='before' else startup.install(after,LAB,fresh=False)
    state={'initial_install':initial,'current_install':install_evidence(),'before_trials':read_data()}
    if edition=='after' and identity['versionCode']<=source['versionCode']:raise ValueError('versionCode did not increase')
    rows=[];journal=dest/'startup-trials.jsonl'
    for index in range(1,31):
        for mode in ('cold','warm'):
            try:row=startup.one(edition,identity,'favorites',mode,index,'upgrade')
            except Exception as exc:
                row=dict(edition=edition,phase='upgrade',mode=mode,round=index,action='favorites',
                         sha256=identity['sha256'],status='failed',reason='harness_'+type(exc).__name__)
            rows.append(row)
            with journal.open('a') as file:print(json.dumps(row),file=file)
            startup.save(dest,rows,{edition:identity})
        if index in (1,5,15,30):
            state['after_'+str(index)]=read_data()
            state['all_verified']=initial==state['current_install'] and all(v.get('ok') for k,v in state.items()
                if k=='before_trials' or k.startswith('after_'))
            (dest/'persisted-fixture.json').write_text(json.dumps(state,indent=2)+'\n')
    failed|=not state['all_verified'] or any(r['status']!='pass' for r in rows)
sys.exit(failed)
