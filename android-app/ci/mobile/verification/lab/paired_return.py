"""Bounded, exact-candidate Cast comparison. All data concerns synthetic authored programmes."""
import io
import json
import os
import re
import subprocess
import time
from pathlib import Path

def fixture_entry():
    from labui import PACKAGE,open_fixture_group,tree,adb,label,clear_playback_intros
    from catalog_view import CHANNEL,bounds,channel_visible,dock_top
    from ui_state import click
    from extended_ui import now
    from xml.etree import ElementTree as ET
    deadline=time.monotonic()+70
    while time.monotonic()<deadline:
        try:
            open_fixture_group('LABGROUP000',r'LAB00000A')
            break
        except (TimeoutError,subprocess.TimeoutExpired,ET.ParseError):
            time.sleep(.5)
    else:raise RuntimeError('Controlled LABGROUP000 with A0 not visible')
    node=None
    for _ in range(6):
        root=tree()
        node=channel_visible(root,PACKAGE,r'LAB00004A','LABGROUP000')
        if node is not None and [v.upper() for v in CHANNEL.findall(label(node))]==['LAB00004A']:break
        package_nodes=[n for n in root.iter('node') if n.get('package')==PACKAGE and n.get('bounds')]
        rectangles=[list(map(int,re.findall(r'-?\d+',n.get('bounds')))) for n in package_nodes]
        w=max(a[2] for a in rectangles);h=max(a[3] for a in rectangles)
        adb('shell','input','swipe',str(w//2),str(round(h*.63)),str(w//2),str(round(h*.39)),'280')
        time.sleep(.25)
    else:raise RuntimeError('Exact A4 row unavailable in synthetic eight-entry list')
    left,top,right,bottom=bounds(node)
    dock=dock_top(root,PACKAGE)
    if dock is not None:bottom=min(bottom,dock-8)
    if right-left<24 or bottom-top<22:raise RuntimeError('A4 is clipped')
    x=left+(right-left)//3;y=(top+bottom)//2
    log=Path(os.environ['GITHUB_WORKSPACE'])/'results'/'controlled-entry.jsonl'
    with log.open('a') as out:print(json.dumps({'stage':'selected-exact-row','row':'LAB00004A','mode':os.environ.get('QA_ACTIVE_VPN'),'bounds':[left,top,right,bottom],'tap':[x,y],'class':node.get('class'),'uptime':time.monotonic()}),file=out)
    adb('shell','input','tap',str(x),str(y));clear_playback_intros(5)
    return 'LAB00004A'
def read_title(path):
    from PIL import Image,ImageOps
    if not path.exists():return {'label':None,'recognitions':[]}
    with Image.open(path) as src:
        im=src.convert('L')
    w,h=im.size;reads=[]
    for x1,y1,x2,y2 in ((.25,.55,.75,.65),(.16,.55,.84,.64),(.02,.01,.54,.07)):
        box=tuple(round(n*(w if i%2==0 else h)) for i,n in enumerate((x1,y1,x2,y2)))
        block=ImageOps.autocontrast(im.crop(box));data=io.BytesIO();block.save(data,format='PNG')
        v=subprocess.run(['tesseract','stdin','stdout','--psm','6'],input=data.getvalue(),capture_output=True,timeout=8)
        raw=v.stdout.decode(errors='replace');match=re.search(r'lab\s*([0-9oOilI]{4,7})\s*([ab])\b',raw,re.I)
        if match:
            digits=match[1].translate(str.maketrans({'O':'0','o':'0','I':'1','i':'1','l':'1'}))
            if digits.isdecimal() and 0<=int(digits)<=6:
                reads.append('LAB'+str(int(digits)).zfill(5)+match[2].upper())
    unique=set(reads)
    return {'label':reads[0] if len(unique)==1 else None,'recognitions':reads}
def verdict(out):
    log=[json.loads(l) for l in (out/'dlna-vpn.jsonl').read_text().splitlines()]
    result=[]
    for name in ('off',):
        stage={r['stage']:r for r in log if r.get('mode')==name}
        local=stage.get('phone-after-stop',{});title=read_title(out/f'phone-play-{name}.png')
        delay=stage.get('controlled-stop-delay',{});stop=stage.get('remote-stop',{});ret=stage.get('local-return-begin',{})
        expected=local.get('requested_last');letter=local.get('letter')
        frames=local.get('frames',[])
        strict=bool(local.get('visible_button_tapped') and expected==letter=='B' and len(frames)==2 and 0<(frames[1]-frames[0])%256<=126 and local.get('server_phone_open')==['B'] and title['label']=='LAB00005B')
        paired=bool(stage.get('fixed-entry',{}).get('row')=='LAB00004A' and stage.get('receiver-zap',{}).get('channel')=='B' and stop.get('soap_stop') and stop.get('receiver_closed') and ret.get('active_slots')==0 and delay.get('within_tolerance') and title['label'] is not None and len(frames)==2 and local.get('server_phone_open'))
        result.append({'mode':name,'starting_row':stage.get('fixed-entry',{}),'vpn_verified':stage.get('android-vpn-state',{}),'requested_last':expected,'phone_letter':letter,'frames':frames,'source_phone_slots':local.get('server_phone_open'),'visible_play':local.get('visible_button_tapped'),'button':stage.get('local-play-touch',{}),'title_before_play':title,'delay':delay,'soap_stop':stop,'observation_complete':paired,'returned_to_requested_B':strict if paired else None})
    (out/'paired-stop-result.json').write_text(json.dumps({'delay_target_s':float(os.environ['STOP_DELAY']),'order':['allow (route vérifiée, sans Cast)','off (mesure)'],'fresh_emulator':True,'entries_total':8,'starting_index':4,'expected_remote_index':5,'scenarios':result},indent=2))
    if not all(r['observation_complete'] and r['returned_to_requested_B'] for r in result):raise SystemExit(1)
def patch(lab):
    lab=Path(lab);ui=lab/'extended_ui.py';s=ui.read_text()
    start=s.index('    from poster_probe import poster,screen\n',s.index('def cast_fixture_phone'));end=s.index('    try:return observe("A",25)',start)
    s=s[:start]+"    from paired_return import fixture_entry\n    fixture_entry()\n"+s[end:];ui.write_text(s)
    dev=lab/'vpn-device.py';s=dev.read_text()
    def once(old,new):
        nonlocal s
        assert s.count(old)==1,old
        s=s.replace(old,new)
    once("    log.emit('phone-before-cast',mode=name,phone_frames=phone)","    if len(phone)!=2:raise RuntimeError('No initial A movement')\n    log.emit('fixed-entry',mode=name,row='LAB00004A',expected_remote='LAB00005B',fixture_size=8)\n    log.emit('phone-before-cast',mode=name,phone_frames=phone)")
    once('    adb("install",str(work/"companion.apk"))', '''    companion=work/"companion.apk"
    remote_apk="/data/local/tmp/seven-paired-vpn.apk"
    adb("push",str(companion),remote_apk,timeout=150)
    result=adb("shell","pm","install","-r",remote_apk,timeout=240)
    if "Success" not in result or not adb("shell","pm","path",vpn,timeout=30).strip().startswith("package:"):
        raise RuntimeError("VPN companion install not confirmed")
''')
    a=s.index("    active_letter='A'");b=s.index('    limit=t+22',a)
    s=s[:a]+"""    nx=control(apk,'next',log.emit)
    t=time.monotonic();tap(nx)
    remote_B=moving('B',t,'receiver-zap')
    active_letter='B';startB=remote_B['t'];delay=float(os.environ['STOP_DELAY'])
    if delay not in (2.0,8.0):raise ValueError('Unexpected stop delay')
    time.sleep(max(0,startB+delay-.9-time.monotonic()))
    stop=control(apk,'stop',log.emit)
    time.sleep(max(0,startB+delay-time.monotonic()))
    t=time.monotonic();tap(stop)
    log.emit('controlled-stop-delay',mode=name,target_s=delay,receiver_first_B=startB,actual_s=round(t-startB,3),within_tolerance=abs(t-startB-delay)<=.75)
"""+s[b:]
    once("    from phone_cast_return import exercise\n    outcome=", "    if not (stopped and closed and len(renderer.active)==0):raise RuntimeError('SOAP Stop or receiver slot not closed')\n    from phone_cast_return import exercise\n    outcome=")
    a=s.index('        for i,name in enumerate((os.environ["VPN_SCENARIO"],)):');b=s.index('            success=log.try_stage',a)
    s=s[:a]+"        log.emit('fresh-off-control',scope='new disposable Android; enable and verify permitted LAN, then turn it off before the single measured session')\n        mode('allow')\n        for i,name in enumerate(('off',)):\n            os.environ['QA_ACTIVE_VPN']=name\n"+s[b:]
    a=s.index('conditions={"android_vpn_verified"');s=s[:a]+"from paired_return import verdict\nverdict(out)\n";dev.write_text(s)
    ui=lab/'extended_ui.py';s=ui.read_text()
    a='detail=str(exc) if isinstance(exc,TimeoutError) else None'
    b='detail=str(exc) if type(exc) in (TimeoutError,RuntimeError) and "http" not in str(exc) else None, stack=[(Path(f.filename).name,f.name,f.lineno) for f in __import__("traceback").extract_tb(exc.__traceback__)[-5:]]'
    assert s.count(a)==1;ui.write_text(s.replace(a,b))
    renderer=lab/'cast_renderer.py';s=renderer.read_text();a='                owner.emit("soap",action=action)';assert s.count(a)==1
    renderer.write_text(s.replace(a,'                owner.emit("soap",action=action,receiver_transport_state=owner.state if action=="GetTransportInfo" else None)'))
if __name__=='__main__':
    import sys
    patch(sys.argv[1])
