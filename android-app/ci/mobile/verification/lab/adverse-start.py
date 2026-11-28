"""Check the same APK under complete disconnection, emulated EDGE and a damaged legacy marker."""
import importlib.util,json,subprocess,sys,time
from pathlib import Path
from xml.etree import ElementTree as ET
import labui
lab=Path(__file__).parent
spec=importlib.util.spec_from_file_location('stable',lab/'startup-stable.py')
st=importlib.util.module_from_spec(spec);spec.loader.exec_module(st)
base,apk,out=map(Path,sys.argv[1:])
rows=[]
def probe(name,ident,mode):
    row=st.one(name,ident,'m3u','cold',1,'adverse')
    row['condition']=mode; rows.append(row)
    (out/'adverse.json').write_text(json.dumps(rows,indent=2))
def marker(value):
    st.adb('shell','am','force-stop',st.LAB)
    path='/data/user/0/'+st.LAB+'/shared_prefs/FlutterSharedPreferences.xml'
    prefs=ET.fromstring(st.adb('shell','cat',path))
    key='flutter.onboarding.completed.v1'
    if value:
        for node in list(prefs):
            if node.get('name')==key:prefs.remove(node)
        ET.SubElement(prefs,'string',{'name':key}).text='controlled-legacy'
        subprocess.run(['adb','shell','tee',path],input=ET.tostring(prefs),check=True,stdout=subprocess.DEVNULL)
        return True
    return any(n.get('name')==key and n.tag=='boolean' and n.get('value')=='true' for n in prefs)

for name,path in [('before',base),('after',apk)]:
    ident=st.install(path,st.LAB,fresh=True)
    for condition in ('external_advertising_denied','offline','mobile_edge_external_services_denied'):
        try:
            if condition=='offline':
                st.adb('shell','svc','wifi','disable');st.adb('shell','svc','data','disable')
            if condition.startswith('mobile_edge'):
                st.adb('shell','svc','wifi','disable');st.adb('shell','svc','data','enable')
                st.adb('emu','network','delay','edge');st.adb('emu','network','speed','edge')
            probe(name,ident,condition)
        finally:
            st.adb('emu','network','delay','none');st.adb('emu','network','speed','full')
            st.adb('shell','svc','data','enable');st.adb('shell','svc','wifi','enable')
ident=st.install(base,st.LAB,fresh=True);probe('before',ident,'uncorrupted')
marker(True);probe('before',ident,'typed_legacy_marker')
ident=st.install(apk,st.LAB,fresh=False);probe('after',ident,'typed_legacy_marker_upgrade')
(out/'adverse-migration.json').write_text(json.dumps(dict(repaired=marker(False)),indent=2))
