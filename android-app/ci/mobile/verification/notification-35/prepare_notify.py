from pathlib import Path
import sys
p=Path(sys.argv[1])
s=p.read_text()
def replace(old,new):
    global s
    if s.count(old)!=1:raise ValueError('Unexpected benchmark source: '+old)
    s=s.replace(old,new)
replace("stable.fixture_db('seed',ident)","from notification_once import permission_record\npermission_record(out,pkg,component,stable.launch,capture,words)\nstable.fixture_db('seed',ident)")
replace(" if mode=='cold':read('shell','am','force-stop',pkg)\n else:read('shell','input','keyevent','KEYCODE_HOME');time.sleep(.6)", """ previous=read('shell','pidof',pkg)
 if mode=='cold':
  subprocess.run(['adb','shell','am','force-stop',pkg],timeout=15,check=True)
 else:
  subprocess.run(['adb','shell','input','keyevent','KEYCODE_HOME'],timeout=12,check=True);time.sleep(.6)
 pre_pid=read('shell','pidof',pkg);pre_focus=stable.foreground()
 pre_valid=not pre_pid if mode=='cold' else bool(previous and previous==pre_pid and pre_focus and pre_focus!=pkg)""")
replace("   successful=True;break","   successful=bool(pre_valid and (mode=='cold' or current_pid==pre_pid));break")
replace("  if tap_time is None and (button or (now>14 and stable.foreground()==pkg and ('home' in text or 'search' in text or 'sport' in text))):","  if tap_time is None and button and stable.foreground()==pkg and not (heading and fixture):")
replace("   x,y=button or (340.5/1080,1672/1920)","   x,y=button")
replace("method='OCR du libellé' if button else 'centre du bouton mesuré sur le témoin'","method='OCR du libellé Favoris visible'")
replace("   read('shell','input','tap',str(round(x*im.width)),str(round(y*im.height)))","   subprocess.run(['adb','shell','input','tap',str(round(x*im.width)),str(round(y*im.height))],timeout=10,check=True)")
replace("captures=captures,labels=sorted(seen)","captures=captures,precondition_verified=pre_valid,pre_pid=pre_pid,post_pid=current_pid,pre_focus=pre_focus,labels=sorted(seen)")
p.write_text(s)
