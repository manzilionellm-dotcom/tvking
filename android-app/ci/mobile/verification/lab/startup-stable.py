#!/usr/bin/env python3
"""Measure cold and warm home-to-touch responses of the installed Android binary."""
import argparse
import collections
from installed_apk import installed_digest
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
import subprocess
import time
from xml.etree import ElementTree as ET

import labui

PLAY='com.manzilionellm.tvking'
LAB=PLAY+'.lab'
REFERENCE={
 '15731725b48b871519611924cff5697af0b89392d954a0fab3c63af3327a930b':'ci-0.4.0-upload-key',
 'a7b123ea9f8dc962c5040f929305027b2e5196cc32a678e5ef9bf8331a550376':'google-signed-0.4.0',
}
HOME=55
ACK=30
TRANSIENT=(ET.ParseError,subprocess.SubprocessError,OSError)
M3U=re.compile(r'^(?:Add an M3U list|Ajouter une liste M3U)$',re.I|re.M)
PERSONAL=re.compile(r'^(?:My own source|Ma source perso(?:nnelle)?)$',re.I|re.M)
SUPPORT=re.compile(r'^(Support|Assistance)$',re.I|re.M)
FORM=re.compile(r'M3U URL|URL M3U|load my channels|charger mes cha|Xtream server|serveur Xtream|My own source|Ma source perso',re.I)
MESSAGE=re.compile(r'Instant message|Message instantané',re.I)
PHONE=re.compile(r'Phone call|Appel téléphonique',re.I)
CANCEL=re.compile(r'^(Cancel|Annuler)$',re.I|re.M)
GROUP=re.compile(r'^Fixture Group$',re.I|re.M)
CHANNEL=re.compile(r'^Fixture Seven A$',re.I|re.M)
BACK_KEY='KEYCODE_BACK'


def adb(*args,timeout=18):
    return labui.adb(*args,timeout=timeout)


def key(name):
    adb('shell','input','keyevent',name)


def pid(package):
    p=subprocess.run(['adb','shell','pidof',package],capture_output=True,text=True,timeout=6)
    return next(iter(re.findall(r'\b\d+\b',p.stdout)),None)


def log_anchor():
    # Les versions anciennes de date(1) peuvent afficher %3N littéralement.
    # logcat sait alors horodater un marqueur unique sur l’horloge du téléphone.
    for fmt in ('+%s.%3N', '+%s.%N'):
        try:
            value = adb('shell', 'date', fmt)
        except TRANSIENT:
            continue
        if re.fullmatch(r'\d+\.\d{3,}', value):
            return value
    token = 'startup_' + str(time.monotonic_ns())
    try:
        adb('shell', 'log', '-t', 'SevenMotionTrial', token)
        lines = adb('logcat', '-d', '-v', 'epoch', '-s', 'SevenMotionTrial:I', '*:S')
    except TRANSIENT:
        return None
    for line in reversed(lines.splitlines()):
        if token in line:
            stamp = re.match(r'\s*(\d+\.\d+)', line)
            if stamp:
                return stamp.group(1)
    # L’absence de mesure d’horloge prive ce seul essai des traces temporelles.
    return None


def diagnostic(package,epoch,known_pid):
    out={'pid_observed':known_pid,'pid_after_failure':pid(package)}
    if epoch is None:
        out['clock_available'] = False
        return out
    def read(*args):
        try:return adb(*args,timeout=10)
        except TRANSIENT:return ''
    crash=read('logcat','-b','crash','-d','-v','epoch','-T',epoch)
    chunks=re.split(r'(?=^[^\n]*AndroidRuntime\s*:\s*FATAL EXCEPTION:)',crash,flags=re.M)
    for part in chunks:
        if re.search(r'Process:\s*'+re.escape(package)+r'(?:,|\s|$)',part):
            # No exception messages, account names, source URLs or device codes are exported.
            out['exceptions']=re.findall(r'(?:AndroidRuntime\s*:\s*(?:Caused by:\s*)?)([\w.$]+(?:Exception|Error))\b',part)[:8]
            out['first_stack']=re.findall(r'\bat ([\w.$<>]+\([\w.$<>:-]+\))',part)[:24]
            break
    events=read('logcat','-b','events','-d','-v','epoch','-T',epoch,'am_anr:I','am_crash:I','*:S')
    package_line=re.compile(r'(?<![\w.])'+re.escape(package)+r'(?![\w.])')
    out['anr_event']=any('am_anr' in l and package_line.search(l) for l in events.splitlines())
    out['crash_event']=any('am_crash' in l and package_line.search(l) for l in events.splitlines())
    native=[l for l in crash.splitlines() if package_line.search(l) and 'Fatal signal' in l]
    if native:
        m=re.search(r'Fatal signal (\d+) \((SIG\w+)\)',native[0])
        if m:out['native_signal']=m[2]
    if known_pid:
        main=read('logcat','--pid',known_pid,'-b','main','-d','-v','epoch','-T',epoch)
        dart=[l for l in main.splitlines() if 'Unhandled Exception' in l]
        if dart:
            m=re.search(r'Unhandled Exception:\s*([A-Za-z_$][\w.$]*)',dart[0])
            if m:out['dart_first_error_class']=m[1]
            out['dart_first_stack']=re.findall(r'#\d+\s+([A-Za-z_$][\w.$<>]+)',main)[:20]
    history=read('shell','dumpsys','activity','exit-info',package)
    # Supply the latest OS exit entry only if it concerns the observed PID.
    pattern=r'timestamp=([^\n]*?)\s+pid=(\d+)[^\n]*?reason=(\d+)\s*\(([^()]*(?:\([^()]*\)[^()]*)?)\)'
    for stamp,p,code,cause in re.findall(pattern,history):
        if known_pid and p==known_pid:
            out['exit_info']={'os_timestamp':stamp,'pid':p,'reason_code':int(code),'reason':cause}
            break
    return out


class TrialFailure(Exception):
    pass


def app_nodes(root,package):
    return [n for n in root.iter('node') if n.get('package')==package and n.get('enabled')=='true']


def find(nodes,pattern):
    for node in nodes:
        if any(pattern.search(s.strip()) for s in (node.get('text',''),node.get('content-desc',''))):
            return node
    return None



def state(root,package,action):
    nodes=app_nodes(root,package)
    if action=='favorites':
        box=lambda n:tuple(map(int,re.findall(r'-?\d+',n.get('bounds',''))))
        visible=[n for n in nodes if len(box(n))==4 and box(n)[2]>box(n)[0] and box(n)[3]>box(n)[1]]
        height=max((box(n)[3] for n in visible),default=1)
        favorite=re.compile(r'^Favorites$|^Favoris$',re.I)
        home=re.compile(r'^Home$|^Accueil$',re.I)
        lower=[n for n in visible if box(n)[1]>height*.63]
        header=find([n for n in visible if box(n)[1]<height*.30 and n.get('class') in ('android.view.View','android.widget.TextView')],favorite)
        wanted=find(visible,re.compile(r'Fixture Seven A',re.I))
        destination=header is not None and wanted is not None
        dock_fav=find([n for n in lower if n.get('clickable')=='true'],favorite)
        if dock_fav is None:dock_fav=find(lower,favorite)
        if dock_fav is None:dock_fav=find([n for n in visible if n.get('clickable')=='true'],favorite)
        if header is not None:return None,destination,True,find(lower,home)
        return dock_fav,False,False,None
    form=(find(nodes,PERSONAL) is not None and find(nodes,re.compile(r'^M3U URL$|^URL M3U$',re.I)) is not None and find(nodes,re.compile(r'Load my channels|Charger mes cha',re.I)) is not None)
    support=find(nodes,MESSAGE) is not None and find(nodes,PHONE) is not None
    group=find(nodes,CHANNEL) is not None and find(nodes,GROUP) is None
    destination={'m3u':form,'support':support,'group':group}[action]
    target=find([n for n in nodes if n.get('clickable')=='true'],{'m3u':M3U,'support':SUPPORT,'group':GROUP}[action])
    if target is None and action=='m3u':
        target=find(nodes,M3U)
    cancel=find(nodes,CANCEL)
    modal=form or support or (action=='group' and group)
    return None if modal else target,destination,modal,cancel

def foreground():
    for command in (('dumpsys','window','displays'),('dumpsys','activity','activities')):
        out=adb('shell',*command,timeout=20)
        current=re.search(r'(?:mCurrentFocus|topResumedActivity|mResumedActivity)[=:]([^\n]+)',out)
        if current:
            comp=re.search(r'\b([a-z][\w.]+)/(?:[\w.]+)',current[1])
            if comp:return comp[1]
    return None

def visible_tags(package):
    patterns={'M3U':M3U,'personal-source':PERSONAL,'support':SUPPORT,'form':FORM,'instant-message':MESSAGE,'call-choice':PHONE,'cancel':CANCEL,'fixture-group':GROUP,'fixture-channel':CHANNEL}
    try:
        nodes=list(labui.tree().iter('node'))
        own=app_nodes(labui.tree(),package)
        return {'known':sorted([k for k,p in patterns.items() if find(own,p) is not None]),'our_widgets':len(own),
                'fields':sum(n.get('class')=='android.widget.EditText' for n in own),'foreground':foreground(),
                'permission_overlay':any(n.get('package','').endswith('permissioncontroller') for n in nodes)}
    except TRANSIENT:return {'snapshot':'temporarily unavailable'}

def stable_target(root,package,action,obs):
    tar=state(root,package,action)[0]
    if tar is None:
        obs.pop('stable_since',None)
        return None
    bound=tar.get('bounds')
    if obs.get('bound')!=bound or 'stable_since' not in obs:
        obs['stable_since']=time.monotonic(); obs['bound']=bound
        return None
    if time.monotonic()-obs['stable_since']>.30:return tar
    return None

def observed_pid(package,previous,observation):
    current=pid(package)
    if current or not previous:return current
    if not previous.isdecimal():raise ValueError('Invalid prior PID')
    # A single empty pidof result has occurred while the same process and
    # activity were visible. Check the exact Linux process and re-poll.
    sources=[]
    for _ in range(3):
        try:
            argv0=adb('shell','cat','/proc/'+previous+'/cmdline',timeout=4).split('\0')[0]
        except TRANSIENT:
            argv0=None
        if argv0==package:
            observation['proc_pid_confirmations']=observation.get('proc_pid_confirmations',0)+1
            return previous
        current=pid(package)
        if current:return current
        sources.append(argv0 is not None)
        time.sleep(.16)
    observation['pid_absence_probes']=observation.get('pid_absence_probes',0)+len(sources)
    return None


def poll(package,deadline,check,observation,*,monitor=False):
    missing=0
    while time.monotonic()<deadline:
        if monitor:
            previous=observation.get('last_pid')
            p=observed_pid(package,previous,observation)
            if previous and p and previous!=p:raise TrialFailure('process_replaced')
            if p:observation['last_pid']=p;missing=0
            else:missing+=1
            if not p and ((previous and missing>=2) or (not previous and missing>=3 and time.monotonic()-observation['start']>8)):
                raise TrialFailure('process_disappeared')
        try:
            root=labui.tree()
        except TRANSIENT:
            observation['hierarchy_errors']+=1
            time.sleep(.12)
            continue
        rows=list(root.iter('node'))
        system=[n for n in rows if n.get('package')=='android']
        if any(re.fullmatch(r"(?:Process system|System UI) isn.t responding",n.get('text',''),re.I) for n in system):
            wait=next((n for n in system if n.get('text','').casefold()=='wait' or n.get('resource-id','').endswith('/aerr_wait')),None)
            if wait is not None:
                labui.tap(wait)
                observation['system_wait_actions']=observation.get('system_wait_actions',0)+1
                continue
        result=check(root)
        if result is not None:return result
        time.sleep(.07)
    raise TrialFailure('deadline')


def activity(package):
    component=adb('shell','cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN',
                  '-c','android.intent.category.LAUNCHER',package).splitlines()[-1]
    if not component.startswith(package+'/'):raise RuntimeError('No launcher for expected package')
    return component


def launch(component):
    adb('shell','am','start','-a','android.intent.action.MAIN','-c',
        'android.intent.category.LAUNCHER','-n',component,timeout=20)


def home_clean(package,component,action,observation,*,bring=False,seconds=17):
    if bring:launch(component)
    deadline=time.monotonic()+seconds
    for step in range(5):
        try:
            root=labui.tree()
        except TRANSIENT:
            if time.monotonic()>=deadline:break
            continue
        target,reply,modal,cancel=state(root,package,action)
        if target is not None:return
        if modal:
            if cancel is not None:labui.tap(cancel)
            else:key(BACK_KEY)
        elif step>=2 and app_nodes(root,package):
            # A residual nested route can have neither a Cancel button nor a visible target.
            key(BACK_KEY)
        else:
            try:
                poll(package,min(deadline,time.monotonic()+4),
                     lambda r:next((True for v in [state(r,package,action)] if v[0] is not None or v[2]),None),
                     observation)
            except TrialFailure:pass
        if time.monotonic()>=deadline:break
    raise TrialFailure('home_not_clean')


def install(path,package,*,fresh):
    if package!=LAB or adb('shell','getprop','ro.kernel.qemu')!='1':
        raise ValueError('Only an emulated 7 MOTION LAB supports this migration test')
    labui.PACKAGE=package
    with path.open('rb') as content:digest=hashlib.file_digest(content,'sha256').hexdigest()
    def installed():
        return ('package:'+package) in adb('shell','pm','list','packages',package,timeout=35).splitlines()
    if fresh and installed():
        response=adb('uninstall',package,timeout=90)
        if 'Success' not in response or installed():raise RuntimeError('A fresh reference requires removal of the existing LAB')
    target='/data/local/tmp/7motion-migration-'+digest[:16]+'.apk'
    try:
        try:
            result=adb('install','-r',str(path),timeout=175)
            if 'Success' not in result:raise RuntimeError('No Package Manager acknowledgement')
        except (*TRANSIENT,RuntimeError):
            # Some API 25 host install streams time out before any package is registered.
            # A committed installation is authenticated below; otherwise use Android's local package manager.
            matching=False
            if installed():
                try:matching=installed_digest(package)==digest
                except (RuntimeError,*TRANSIENT):pass
            if not matching:
                adb('wait-for-device',timeout=45)
                adb('push',str(path),target,timeout=210)
                exact=adb('shell','toybox','sha256sum',target,timeout=150).split()
                if not exact or exact[0]!=digest:raise ValueError('Transferred file digest is different')
                result=adb('shell','pm','install','-r',target,timeout=210)
                if 'Success' not in result:raise RuntimeError('No local Package Manager acknowledgement')
    finally:
        subprocess.run(['adb','shell','rm','-f',target],capture_output=True,timeout=14)
    labui.isolate_app()
    for command in (['clear-permission-flags',package,'android.permission.POST_NOTIFICATIONS','user-set','user-fixed'],
                    ['grant',package,'android.permission.POST_NOTIFICATIONS']):
        subprocess.run(['adb','shell','pm',*command],capture_output=True,timeout=12)
    paths=adb('shell','pm','path',package).splitlines()
    if len(paths)!=1:raise RuntimeError('Expected a single installed APK')
    digest=installed_digest(package)
    with path.open('rb') as f:source=hashlib.file_digest(f,'sha256').hexdigest()
    if digest!=source:raise RuntimeError('Installed and supplied APK SHA-256 differ')
    d=adb('shell','dumpsys','package',package)
    return {'package':package,'sha256':digest,'versionName':re.search(r'\bversionName=(\S+)',d)[1],
            'versionCode':int(re.search(r'\bversionCode=(\d+)',d)[1]),'component':activity(package)}


def one(edition,identity,action,mode,round_index,phase):
    package,component=identity['package'],identity['component']
    labui.PACKAGE=package
    obs={'hierarchy_errors':0,'start':time.monotonic()}
    row={'edition':edition,'phase':phase,'mode':mode,'round':round_index,'action':action,
         'package':package,'sha256':identity['sha256'],'network':'application external IPv4/IPv6 blocked'}
    epoch=log_anchor();prepid=None
    try:
        if mode=='cold':
            adb('shell','am','force-stop',package)
            if pid(package): raise TrialFailure('cold_precondition_process_present')
        else:
            prepid=pid(package)
            if prepid is None:row['untimed_warm_recovery']=True
            home_clean(package,component,action,obs,bring=True)
            prepid=pid(package)
            if not prepid:raise TrialFailure('warm_precondition_no_process')
            key('KEYCODE_HOME')
            time.sleep(.3)
            if observed_pid(package,prepid,obs)!=prepid:raise TrialFailure('warm_precondition_process_changed')
            # HOME must actually have moved the measured activity out of the foreground.
            focus=foreground()
            if not focus or focus==package:raise TrialFailure('warm_precondition_foreground_unknown')
        epoch=log_anchor()
        obs['start']=time.monotonic()
        launch(component)
        target=poll(package,obs['start']+HOME,lambda r:stable_target(r,package,action,obs),obs,monitor=True)
        touch=time.monotonic()
        row['home_target_bounds']=target.get('bounds')
        row['stage']='touch_dispatched'
        labui.tap(target)
        poll(package,min(obs['start']+HOME+ACK,touch+ACK),
             lambda r:True if state(r,package,action)[1] else None,obs,monitor=True)
        response=time.monotonic()
        observed=observed_pid(package,obs.get('last_pid') or prepid,obs)
        if not observed:raise TrialFailure('process_disappeared_after_response')
        if mode=='warm' and observed!=prepid:raise TrialFailure('warm_process_restarted')
        row.update(status='pass',home_response_ms=round((response-obs['start'])*1000),
                   first_touch_ms=round((touch-obs['start'])*1000),
                   touch_confirmation_ms=round((response-touch)*1000))
    except (TrialFailure,*TRANSIENT) as e:
        row['visible_at_failure']=visible_tags(package)
        row.update(status='failed',reason=str(e) if isinstance(e,TrialFailure) else type(e).__name__)
        try:row['diagnostic']=diagnostic(package,epoch,obs.get('last_pid') or prepid)
        except TRANSIENT as diag_error:row['diagnostic_error']=type(diag_error).__name__
    finally:
        row['hierarchy_errors']=obs['hierarchy_errors']
        row['proc_pid_confirmations']=obs.get('proc_pid_confirmations',0)
        row['pid_absence_probes']=obs.get('pid_absence_probes',0)
        # Closing the known destination and verifying that it vanished is outside the timed interval.
        try:
            if pid(package):home_clean(package,component,action,obs)
        except (TrialFailure,*TRANSIENT):row['cleanup']='home_not_confirmed'
    return row


def stats(values):
    if not values:return None
    values=sorted(values)
    return {'median':statistics.median(values),'p95':values[math.ceil(.95*len(values))-1],'worst':values[-1]}


def save(dest,rows,identities):
    groups=collections.defaultdict(list)
    for row in rows:groups[(row['phase'],row['edition'],row['mode'],row['action'])].append(row)
    summary=[]
    for group,entries in groups.items():
        kept=[r['home_response_ms'] for r in entries if r.get('status')=='pass']
        summary.append({'phase':group[0],'edition':group[1],'mode':group[2],'action':group[3],'attempted':len(entries),
                        'successful':len(kept),'failures':len(entries)-len(kept),'successful_ms':stats(kept),
                        'failure_causes':dict(collections.Counter(r.get('reason') for r in entries if r.get('status')!='pass'))})
    tmp=dest/'startup-summary.tmp'
    tmp.write_text(json.dumps({'identities':identities,'series':summary},indent=2)+'\n');tmp.replace(dest/'startup-summary.json')


def fixture_db(mode,identity):
    package=identity['package']
    if package!=LAB:
        if package!=PLAY or identity['sha256'] not in {
            '15731725b48b871519611924cff5697af0b89392d954a0fab3c63af3327a930b',
            'dcb8e45768232dc1d5f382f2108cd935cb0174725297dade3524fc49643783d4',
        } or adb('shell','getprop','ro.kernel.qemu')!='1':
            raise ValueError('Données de test autorisées uniquement sur le banc identifié')
    tool='/data/local/tmp/seven-lab-compat';root='/data/user/0/'+package
    if mode=='seed':
        launch(identity['component'])
        deadline=time.monotonic()+135
        while time.monotonic()<deadline:
            try:
                rows=adb('shell',tool,'verify',root+'/app_flutter/tv_king.db',timeout=12)
                prefs=adb('shell','cat',root+'/shared_prefs/FlutterSharedPreferences.xml',timeout=12)
                if rows=='0,0,0' and ET.fromstring(prefs).tag=='map':break
            except (OSError,ET.ParseError,subprocess.SubprocessError):
                pass
            time.sleep(.75)
        else:raise RuntimeError('running reference did not create the required SQLite schema and preferences')
    adb('shell','am','force-stop',package)
    counts=adb('shell',tool,mode,root+'/app_flutter/tv_king.db')
    if counts!='1,1,1':raise RuntimeError('unexpected persisted lab rows')
    from upgrade_data import PREFIX,PREF_KEY
    path=root+'/shared_prefs/FlutterSharedPreferences.xml'
    xml=ET.fromstring(adb('shell','cat',path))
    item=xml.find(f"string[@name='{PREF_KEY}']")
    if mode=='seed':
        if item is not None:xml.remove(item)
        progress={'key':'lab.film','positionMs':73000,'durationMs':155000,'updatedAt':1795600000000,
                  'name':'Fixture Film','streamUrl':'http://127.0.0.1:9/controlled.mp4','isEpisode':False}
        ET.SubElement(xml,'string',{'name':PREF_KEY}).text=PREFIX+json.dumps([json.dumps(progress)])
        subprocess.run(['adb','shell','tee',path],input=ET.tostring(xml),stdout=subprocess.DEVNULL,check=True)
    else:
        if item is None:raise RuntimeError('persisted playback position missing')
        stored=json.loads(item.text.removeprefix(PREFIX))
        if not any(json.loads(s).get('key')=='lab.film' and json.loads(s).get('positionMs')==73000 for s in stored):
            raise RuntimeError('persisted playback position changed')
    return {'playlist_channel_favorite_counts':counts,'position_ms':73000}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=['fresh','upgrade'])
    parser.add_argument('reference',type=Path,help='CI Play 0.4.0 for fresh; older same-signed LAB for upgrade')
    parser.add_argument('candidate',type=Path)
    parser.add_argument('dest',type=Path)
    parser.add_argument('--rounds',type=int,default=30)
    parser.add_argument('--populated-action',choices=['support','group','favorites'],default='favorites')
    args=parser.parse_args()
    if not 1<=args.rounds<=100:raise ValueError('round count outside 1..100')
    if adb('shell','getprop','ro.kernel.qemu')!='1':
        raise RuntimeError('fresh and update series require a disposable emulator')
    dest=args.dest;dest.mkdir(parents=True,exist_ok=True)
    journal=dest/'startup-trials.jsonl'
    if journal.exists():
        dest=dest/time.strftime('run-%Y%m%d-%H%M%S');dest.mkdir()
        journal=dest/'startup-trials.jsonl'
    rows=[];identities={}
    def record(edition,mode,i,action):
        ident=identities[edition]
        try:row=one(edition,ident,action,mode,i,args.phase)
        except Exception as e:
            # An infrastructure failure is an attempted, unmeasured trial; continue with the next.
            row={'edition':edition,'mode':mode,'phase':args.phase,'round':i,'action':action,
                 'sha256':ident['sha256'],'status':'failed','reason':'harness_'+type(e).__name__}
        rows.append(row)
        with journal.open('a') as f:f.write(json.dumps(row)+'\n')
        save(dest,rows,identities)
    if args.phase=='fresh':
        ref=install(args.reference,PLAY,fresh=True)
        label=REFERENCE.get(ref['sha256'])
        if not label or ref['versionName']!='0.4.0' or ref['versionCode']!=1795606268:
            raise RuntimeError('reference does not match the verified CI or Google-signed 0.4.0 artifact')
        identities[label]=ref
        identities['lab-candidate']=install(args.candidate,LAB,fresh=True)
        editions=list(identities)
        for index in range(args.rounds):
            for edition in editions if index%2==0 else reversed(editions):
                for mode in ('cold','warm'):record(edition,mode,index+1,'m3u')
    else:
        import os
        # Each disposable AVD installs the exact BASE first. In the update case
        # the package manager upgrades immediately after the verified fixture.
        # A fault in the reference's subsequent 30 starts cannot mask LAB results.
        target=os.environ['SEVEN_UPGRADE_EDITION']
        before=install(args.reference,LAB,fresh=True)
        fixture_db('seed',before)
        def inspect():
            root='/data/user/0/'+LAB
            counts=adb('shell','/data/local/tmp/seven-lab-compat','verify',root+'/app_flutter/tv_king.db')
            folder=root+'/shared_prefs/'
            from upgrade_data import PREFIX,PREF_KEY
            counts_meta={}
            for filename in ('FlutterSharedPreferences.xml','FlutterSharedPreferences.xml.bak'):
                ps=subprocess.run(['adb','shell','cat',folder+filename],capture_output=True,timeout=15)
                if ps.returncode!=0:continue
                try:doc=ET.fromstring(ps.stdout)
                except ET.ParseError:continue
                matches=[]
                for node in doc:
                    key=node.get('name','')
                    if not key.startswith(PREF_KEY):continue
                    detail={'default_profile':key==PREF_KEY,'xml_type':node.tag}
                    try:
                        values=json.loads(node.text.removeprefix(PREFIX))
                        positions=[json.loads(x).get('positionMs') for x in values if json.loads(x).get('key')=='lab.film']
                    except (ValueError,TypeError,AttributeError):positions=[]
                    detail['expected_73s']=73000 in positions
                    matches.append(detail)
                counts_meta[filename]=matches
            primary=counts_meta.get('FlutterSharedPreferences.xml',[])
            return {'playlist_channel_favorite_counts':counts,'expected_73s_in_primary_prefs':any(x['expected_73s'] for x in primary),'matching_files':counts_meta}
        states={'old_seed_verified':inspect()}
        if not states['old_seed_verified']['expected_73s_in_primary_prefs']:raise RuntimeError('seed was not readable before upgrade')
        prev=adb('shell','dumpsys','package',LAB)
        if target=='after':
            ident=install(args.candidate,LAB,fresh=False)
            if ident['versionCode']<=before['versionCode']:raise RuntimeError('expected an upgrade')
            label='lab-after-update'
        elif target=='before':ident=before;label='lab-before-update'
        else:raise ValueError('unexpected edition')
        curr=adb('shell','dumpsys','package',LAB)
        def same(pat):
            a=re.search(pat,prev);b=re.search(pat,curr);return bool(a and b and a[1]==b[1])
        states['same_application_uid']=same(r'\b(?:userId|appId)=(\d+)')
        states['same_initial_installation']=same(r'\bfirstInstallTime=([^\n]+)')
        states['at_measurement_start']=inspect()
        identities[label]=ident
        path=dest/'upgrade-state-timeline.json'
        path.write_text(json.dumps(states,indent=2))
        for index in range(args.rounds):
            for mode in ('cold','warm'):record(label,mode,index+1,args.populated_action)
            if index in (0,4,14,29):
                states['after_pair_'+str(index+1)]=inspect()
                path.write_text(json.dumps(states,indent=2))
        states['final']=inspect()
        path.write_text(json.dumps(states,indent=2))
    return int(any(r['status']!='pass' for r in rows))


if __name__=='__main__':raise SystemExit(main())
