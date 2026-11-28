"""Reach the original Android Cast sender and inspect its real native chooser, with no genuine TV."""
from pathlib import Path
import json,re,struct,subprocess,sys,tempfile,time
from cast_renderer import BASE,PORT,Renderer
from extended_ui import prepare_apk,cast_fixture_phone,controls,observe
from ui_state import click,curated_state
from labui import PACKAGE,adb,tree,label,locate
apk,out=map(Path,sys.argv[1:])
path=out/'chromecast-sender.jsonl'
def emit(stage,**v):
    with path.open('a')as f:f.write(json.dumps(dict(stage=stage,t=time.monotonic(),**v))+'\n')
def name(s):return b''.join(bytes([len(x)])+x.encode('ascii')for x in s.rstrip('.').split('.'))+b'\0'
def record(k,t,data):return name(k)+struct.pack('!HHIH',t,1,5,len(data))+data
def packet():
    service='_googlecast._tcp.local';device='SevenFixture.'+service;host='seven-receiver.local'
    txt_values=['fn=7 MOTION Cast Fixture','md=Chromecast','id=11111111222233334444555555555555','ca=5','st=0']
    txt=b''.join(bytes([len(v)])+v.encode() for v in txt_values)
    return struct.pack('!HHHHHH',0,0x8400,0,4,0,0)+record(service,12,name(device))+record(device,33,struct.pack('!HHH',0,0,18756)+name(host))+record(device,16,txt)+record(host,1,b'\x7f\0\0\1')
with tempfile.TemporaryDirectory() as stage,Renderer(Path(stage))as server:
    tmp=Path(stage);adb('reverse',f'tcp:{PORT}',f'tcp:{PORT}')
    # The delegated native sender may run inside Google Play services as well as the
    # app. Neither process may leave this synthetic emulator's loopback for the test.
    gms=adb('shell','cmd','package','list','packages','-U','com.google.android.gms')
    found=re.search(r'^package:com\.google\.android\.gms uid:(\d+)$',gms,re.M)
    if found:
        for table in ('iptables','ip6tables'):
            rule=['OUTPUT','!','-o','lo','-m','owner','--uid-owner',found[1],'-j','REJECT']
            adb('shell',table,'-I',*rule);adb('shell',table,'-C',*rule)
    emit('delegated-service-isolation',google_play_services_present=bool(found),external_allowed=False)
    emit('installed',sha256=prepare_apk(apk),physical_google_receiver=False,fixture='mDNS announcement only, no authenticated Cast receiver')
    try:
        phone=cast_fixture_phone(BASE+'/catalog.m3u');emit('phone-before',previous=phone.get('previous'),frame=phone.get('frame'))
        uid=re.search(r'uid:(\d+)',adb('shell','cmd','package','list','packages','-U',PACKAGE))[1]
        core=tmp/'seven-chrome';blob=tmp/'mdns.bin';blob.write_bytes(packet())
        subprocess.run(['cc','-static','-Os','-s',str(Path(__file__).with_name('chrome_mdns.c')),'-o',str(core)],check=True)
        adb('push',str(core),'/data/local/tmp/seven-chrome');adb('push',str(blob),'/data/local/tmp/seven-mdns.bin')
        adb('shell','chmod','0755','/data/local/tmp/seven-chrome')
        logger=tmp/'sent';lf=logger.open('w')
        proc=subprocess.Popen(['adb','shell','/data/local/tmp/seven-chrome',uid,'/data/local/tmp/seven-mdns.bin'],stdout=lf,stderr=subprocess.STDOUT)
        try:
            click(controls(r'Send to a TV|Casting.*manage|Envoyer.*télé|Diffusion.*gérer'))
            tile=None
            for attempt in range(3):
                try:tile=locate('7 MOTION Cast Fixture',12);break
                except TimeoutError:
                    if attempt<2:
                        try:click(locate(r'^(Refresh|Actualiser)$',5))
                        except TimeoutError:pass
            if tile is None:
                emit('mdns-choice',visible=False,counts=len(logger.read_text().splitlines()),ui=curated_state())
            else:
                emit('mdns-choice',visible=True);t=time.monotonic();click(tile)
                limit=t+40;first=0;chooser=[];seen=set()
                while time.monotonic()<limit:
                    ns=list(tree().iter('node'))
                    for n in ns:
                        word=label(n);rid=n.get('resource-id')or '';cls=n.get('class')or ''
                        if re.search(r'mr_chooser|mr_route|media_route',rid,re.I) or re.search(r'Cast to|Choose a device|Searching for devices|No devices found|Select a device|Caster sur|Aucun appareil',word,re.I):
                            if not first:first=time.monotonic()
                            if (rid,cls)not in seen:
                                seen.add((rid,cls));chooser.append({'class':cls,'resource':rid,'known_label':next((v for v in ['Cast to','Choose a device','Searching for devices','No devices found','Select a device','Caster sur','Aucun appareil']if v.lower()in word.lower()),None)})
                    time.sleep(.4)
                emit('native-picker',first_ms=round((first-t)*1000) if first else None,views=chooser,
                     physical_screen_observed=False,television_image_ms=None,authenticated_cast_session=False)
            adb('shell','input','keyevent','KEYCODE_BACK')
            try:
                pixels=observe('A',20);emit('phone-return',previous=pixels['previous'],frame=pixels['frame'])
            except TimeoutError:emit('phone-return',moving=None)
        finally:
            subprocess.run(['adb','shell','pkill','-f','^/data/local/tmp/seven-chrome '],capture_output=True);proc.terminate();lf.close()
    except Exception as ex:
        import traceback
        emit('incomplete',error=type(ex).__name__,stack=[(Path(f.filename).name,f.name,f.lineno) for f in traceback.extract_tb(ex.__traceback__)[-4:]],ui=curated_state())

if not any(record.get("stage")=="native-picker" and record.get("views") for record in map(json.loads,path.read_text().splitlines())):raise SystemExit(1)
