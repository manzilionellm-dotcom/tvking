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

def net_command(*args):
    failure=None
    for _ in range(2):
        try:
            return st.adb(*args,timeout=35)
        except (OSError,subprocess.SubprocessError) as exc:
            failure=type(exc).__name__
    raise RuntimeError("Network setting unavailable: "+args[-2]+" "+args[-1]+" "+str(failure))

def restore(condition):
    if condition=='external_advertising_denied': return
    ops=[('shell','svc','data','enable'),('shell','svc','wifi','enable')]
    if condition.startswith('mobile_edge'):
        ops[:0]=[('emu','network','delay','none'),('emu','network','speed','full')]
    for op in ops:
        try: net_command(*op)
        except RuntimeError as error:
            rows.append({'stage':'restore','condition':condition,'reason':str(error)})
            (out/'adverse.json').write_text(json.dumps(rows,indent=2))

for name,path in [('before',base),('after',apk)]:
    ident=st.install(path,st.LAB,fresh=True)
    for condition in ('external_advertising_denied','offline','mobile_edge_external_services_denied'):
        try:
            if condition=='offline':
                net_command('shell','svc','wifi','disable');net_command('shell','svc','data','disable')
            if condition.startswith('mobile_edge'):
                net_command('shell','svc','wifi','disable');net_command('shell','svc','data','enable')
                net_command('emu','network','delay','edge');net_command('emu','network','speed','edge')
            probe(name,ident,condition)
        except (RuntimeError,OSError,subprocess.SubprocessError) as ex:
            rows.append({'edition':name,'condition':condition,'status':'unmeasured','reason':type(ex).__name__})
            (out/'adverse.json').write_text(json.dumps(rows,indent=2))
        finally:
            restore(condition)
ident=st.install(base,st.LAB,fresh=True);probe('before',ident,'uncorrupted')
marker(True);probe('before',ident,'typed_legacy_marker')
ident=st.install(apk,st.LAB,fresh=False);probe('after',ident,'typed_legacy_marker_upgrade')
(out/'adverse-migration.json').write_text(json.dumps(dict(repaired=marker(False)),indent=2))
