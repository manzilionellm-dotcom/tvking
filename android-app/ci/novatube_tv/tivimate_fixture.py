#!/usr/bin/env python3
"""Essai TiviMate 5.3.3 sur émulateur TV36 jetable. Transmission explicite du consentement requise."""

import argparse
import hashlib
import statistics
import json
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

from channel_failure_benchmark import PORT, PLAYLIST, Scenario, PlaybackUI, TITLES, exercise, fixture, launch as nova_launch, observe, summarize
from benchmark_launcher import preflight, start, foreground, shell
from competitor_playback import normalize, prepare, visible

PKG = 'ar.tvplayer.tv'
SHA = 'beaebb25bf818450bf496d4cefb16885b190f156815dea280c31eaae0909ee6c'


def native_controls(ui):
    path = '/data/local/tmp/tivi-native.xml'
    ui.adb('shell','rm','-f',path)
    ui.adb('shell','uiautomator','dump',path,timeout=10)
    root = ET.fromstring(ui.adb('exec-out','cat',path))
    parents = {child:parent for parent in root.iter() for child in parent}
    controls, focus, elements = {}, None, []
    for node in root.iter('node'):
        if node.get('package') != PKG or node.get('enabled')!='true': continue
        coords = tuple(map(int,re.findall(r'\d+',node.get('bounds',''))))
        if len(coords)!=4 or coords[2]<=coords[0] or coords[3]<=coords[1]: continue
        name = normalize(node.get('text','') or node.get('content-desc',''))
        if node.get('focused')=='true': focus = node
        if node.get('class','').endswith('EditText'): elements.append(node)
        if not name or len(name)>125: continue
        action=node
        while action is not None and not any(action.get(k)=='true' for k in ('focusable','clickable')):
            action=parents.get(action)
        if action is None or action.get('package')!=PKG or len(list(action.iter()))>12: continue
        controls.setdefault(name,[]).append(action)
    return controls,focus,elements


def box(node):
    if node is None: return None
    coords=list(map(int,re.findall(r'\d+',node.get('bounds',''))))
    if len(coords)!=4: return None
    return (coords[0]+coords[2])/2,(coords[1]+coords[3])/2


def activate(ui, label, trace):
    # Sur la TV, le toucher peut seulement donner le focus. OK est réservé au libellé désigné.
    previous=None; stationary=0
    for step in range(14):
        controls,focus,_=native_controls(ui)
        matches=controls.get(label,[])
        if len(matches)!=1: raise RuntimeError(f'No unique accessible control for {label}')
        target=matches[0]
        if focus is target or (focus is not None and focus in list(target.iter())):
            dispatched=time.monotonic()
            ui.adb('shell','input','keyevent','KEYCODE_DPAD_CENTER')
            trace.append({'label':label,'input':'DPAD_CENTER','focus_confirmed':True})
            time.sleep(.2)
            return dispatched
        fc,tc=box(focus),box(target)
        trace.append({'target':label,'focus_xy':fc,'target_xy':tc})
        stationary=stationary+1 if previous==fc else 0
        previous=fc
        if fc is None or tc is None:
            directions=['RIGHT','DOWN','LEFT','UP']
        else:
            dx,dy=tc[0]-fc[0],tc[1]-fc[1]
            h='RIGHT' if dx>=0 else 'LEFT';v='DOWN' if dy>=0 else 'UP'
            directions=[h,v] if abs(dx)>=abs(dy) else [v,h]
            directions+=['LEFT' if h=='RIGHT' else 'RIGHT', 'UP' if v=='DOWN' else 'DOWN']
        # Le texte d'une longue licence peut défiler sans déplacement du focus. Autoriser trois flèches.
        direction=directions[min(stationary//3,len(directions)-1)]
        ui.adb('shell','input','keyevent','KEYCODE_DPAD_'+direction)
        time.sleep(.2)
    raise RuntimeError(f'D-pad could not establish focus on {label}')


def accept_terms(ui, component, report):
    ui.adb('shell','am','start','-n',component)
    for _ in range(6):
        controls,_=visible(ui);terms=' '.join(controls)
        if ('terms of use' in terms or 'indemnif' in terms) and 'accept' in controls: break
        time.sleep(.8)
    else: raise RuntimeError('No verified TiviMate terms screen and Accept control')
    report['remote_actions']=[]
    # Le panneau bloque le bouton tant que le texte n'a pas défilé. Des flèches ne valident rien.
    for batch in range(9):
        screen, _ = visible(ui)
        body = ' '.join(screen)
        if 'english version prevails' in body or ('severability' in body and 'language' in body):
            report['terms_scrolled_to_end']=True
            break
        ui.adb('shell','input','keyevent','KEYCODE_PAGE_DOWN')
        for _ in range(6):
            ui.adb('shell','input','keyevent','KEYCODE_DPAD_DOWN')
            time.sleep(.08)
        time.sleep(.3)
    # TAB est une action Android standard de déplacement du focus. La validation demeure limitée
    # à l'unique bouton Accept appartenant à TiviMate, jamais à Decline, à un lien ou à un autre texte.
    accepted=False
    for step in range(12):
        ctrls,focus,_=native_controls(ui)
        matches=ctrls.get('accept',[])
        if len(matches)==1 and focus is not None and (focus is matches[0] or focus in list(matches[0].iter()) or
                (matches[0] in list(focus.iter()) and len(list(focus.iter()))<=5)):
            ui.adb('shell','input','keyevent','KEYCODE_DPAD_CENTER')
            report['remote_actions'].append({'label':'accept','input':'DPAD_CENTER','focus_confirmed':True})
            accepted=True
            break
        report['remote_actions'].append({'target':'accept','tab':step,'focus_xy':box(focus)})
        ui.adb('shell','input','keyevent','KEYCODE_TAB');time.sleep(.12)
    if not accepted:
        activate(ui,'accept',report['remote_actions'])
    for _ in range(5):
        controls,_=visible(ui)
        if 'terms of use' not in controls and not any('indemnif' in l for l in controls):
            report['terms_action']='confirmed transition away from the terms screen after focused Accept'
            return
        time.sleep(.6)
    raise RuntimeError('TV focus and OK verified on Accept, but the terms screen persisted')


def navigate_tivimate(ui, component, report):
    trace=report.setdefault('remote_actions',[])
    typed=False; last=None; unchanged=0
    ui.adb('shell','am','start','-n',component)
    for _ in range(40):
        ctrls,focus,editors=native_controls(ui)
        labels=set(ctrls)
        public_labels,_=visible(ui)
        layout=' '.join(public_labels)
        report['last_screen_controls']=[v for v in public_labels if len(v)<120][:70]
        if 'terms of use' in public_labels and 'accept' in public_labels:
            raise RuntimeError('Unexpected return to terms after authorized acceptance')
        channel=normalize(TITLES['A']); target_label=next((v for v in ctrls if v==channel),None)
        if target_label:
            start=activate(ui,target_label,trace)
            first=observe(ui,start,6,'A')
            if first['motion_upper_s'] is not None:
                return first|{'opening_metric':'focused selection dispatch to full-screen motion'}
            # Un appui supplémentaire sur la même chaîne ouvre le plein écran depuis certains guides.
            controls,focus,_=native_controls(ui)
            if channel in controls:
                t=activate(ui,channel,trace);again=observe(ui,t,16,'A')
                if again['motion_upper_s'] is not None:
                    return again|{'opening_metric':'focused guide confirmation to full-screen motion'}
            raise RuntimeError('Channel A selected but full-screen video movement unverified')
        if editors and not typed and any(x in layout for x in ('playlist','url','address')):
            if not any(n.get('focused')=='true' for n in editors):
                e=box(editors[0]);ui.adb('shell','input','tap',str(int(e[0])),str(int(e[1])))
            ui.adb('shell','input','text',PLAYLIST)
            ui.adb('shell','input','keyevent','KEYCODE_ENTER');time.sleep(.6)
            typed=True;trace.append({'action':'enter local fixture URL'});continue
        options=(('next','done','finish','save playlist','ok','all channels','tv guide','channels','live tv','got it') if typed else
                 ('add playlist','add your playlist','m3u playlist','enter url','playlist url','m3u url'))
        choice=next((v for v in options if v in labels),None)
        event=(choice, tuple(sorted(labels)))
        unchanged=unchanged+1 if event==last else 0;last=event
        if unchanged>2: raise RuntimeError('Wizard made no further progress: '+str(choice))
        if choice:
            activate(ui,choice,trace)
        elif typed:
            t=time.monotonic();post=observe(ui,t,3,'A')
            if post['motion_upper_s'] is not None:
                return post|{'opening_metric':'post-wizard playback observation; excludes selection latency'}
        time.sleep(.5)
    raise RuntimeError('Playlist wizard did not reach playable test channel')


def calibrate(ui, report):
    # Prouver séparément les deux commandes de la télécommande, sans les compter comme zaps mesurés.
    # L'orientation des numéros de chaîne varie suivant les lecteurs et les listes.
    actions = report['remote_calibration'] = []
    for next_key, prev_key in [('KEYCODE_CHANNEL_DOWN', 'KEYCODE_CHANNEL_UP'),
                               ('KEYCODE_CHANNEL_UP', 'KEYCODE_CHANNEL_DOWN'),
                               ('KEYCODE_DPAD_DOWN', 'KEYCODE_DPAD_UP')]:
        if observe(ui, time.monotonic(), 4, 'A')['motion_upper_s'] is None:
            raise RuntimeError('Cannot calibrate the TV remote from confirmed channel A')
        start = time.monotonic()
        ui.adb('shell', 'input', 'keyevent', next_key)
        to_b = observe(ui, start, 8, 'B')
        actions.append({'next_key': next_key, 'target_B_confirmed': to_b['motion_upper_s'] is not None})
        if to_b['motion_upper_s'] is None:
            continue
        start = time.monotonic()
        ui.adb('shell', 'input', 'keyevent', prev_key)
        to_a = observe(ui, start, 10, 'A')
        actions[-1].update({'prev_key': prev_key, 'target_A_confirmed': to_a['motion_upper_s'] is not None})
        if to_a['motion_upper_s'] is not None:
            return next_key, prev_key
        break
    raise RuntimeError('Two-channel remote round trip unverified')


def bootstrap(args):
    report = {'device': {'image': 'system-images;android-36;android-tv;x86_64',
                         'api': shell('getprop', 'ro.build.version.sdk'),
                         'leanback': 'android.software.leanback' in shell('pm', 'list', 'features'),
                         'abis': shell('getprop', 'ro.product.cpu.abilist'),
                         'ram_kib': int(shell('head','-1','/proc/meminfo').split()[1])}, 'apps': {}}
    for name,pkg,path,expected in [('TiviMate',PKG,args.tivimate_apk,SHA),
            ('NOVATUBE','com.sevenmotion.novatube.tv.qa',args.nova_apk,
             'e7214f948ea98dce732696cadeedcbc393c5ded015524e6b690ee21a03a655fc')]:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != expected: raise RuntimeError('Unexpected APK bytes for '+name)
        verified = subprocess.check_output(['apksigner','verify','--print-certs',str(path)],text=True)
        certificate = re.search(r'certificate SHA-256 digest: ([0-9a-f]+)', verified)
        badging = subprocess.check_output(['aapt','dump','badging',str(path)],text=True)
        version = re.search(r"^package: name='([^']+)' versionCode='([^']+)' versionName='([^']+)'", badging,re.M)
        if not certificate or not version or version[1] != pkg: raise RuntimeError('Unexpected APK identity')
        t = time.monotonic()
        result = subprocess.check_output(['adb','install',str(path)],text=True,timeout=80)
        if 'Success' not in result: raise RuntimeError('Installation not confirmed')
        install_ms = round((time.monotonic()-t)*1000)
        comp = shell('cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c',
                     'android.intent.category.LEANBACK_LAUNCHER',pkg).splitlines()[-1]
        if not comp.startswith(pkg+'/'): raise RuntimeError('Launcher activity not found')
        app = report['apps'][name] = {'package':pkg,'version_name':version[3],'version_code':version[2],
                  'sha256':digest,'signer':certificate[1],'installed_ms':install_ms,'component':comp,
                  'launcher_category':'LEANBACK_LAUNCHER','cold_window_samples_ms':[]}
        try:
            preflight(app)
            for i in range(5):
                shell('input','keyevent','KEYCODE_HOME')
                shell('am','force-stop',pkg)
                launch_fields = start(app)
                if launch_fields.get('LaunchState')=='COLD' and foreground(pkg) and launch_fields.get('TotalTime','').isdigit():
                    app['cold_window_samples_ms'].append(int(launch_fields['TotalTime']))
                time.sleep(.5)
        except (OSError,RuntimeError,subprocess.SubprocessError) as err:
            app['launch_warning'] = str(err)
        if app['cold_window_samples_ms']:
            app['median_cold_window_ms'] = statistics.median(app['cold_window_samples_ms'])
        shell('am','force-stop',pkg)
        (args.output/'launch.json').write_text(json.dumps(report,indent=2)+'\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--consent-tivimate-533', action='store_true')
    parser.add_argument('--player', choices=['TiviMate','NOVATUBE'], default='TiviMate')
    parser.add_argument('--bootstrap', action='store_true')
    parser.add_argument('--tivimate-apk',type=Path)
    parser.add_argument('--nova-apk',type=Path)
    args = parser.parse_args()
    if args.bootstrap: return bootstrap(args)
    if args.player == 'TiviMate' and not args.consent_tivimate_533:
        parser.error('Explicit approval of TiviMate 5.3.3 terms for this test is required')
    serial = os.environ.get('ANDROID_SERIAL', '')
    launch = json.loads((args.output/'launch.json').read_text())
    tivi = args.player == 'TiviMate'
    player = launch['apps'][args.player]
    pkg = player['package']
    if not serial.startswith('emulator-') or launch['device']['api'] != '36' or not launch['device']['leanback']:
        raise RuntimeError('Requires the disposable Android TV 36 lab')
    if tivi and (player.get('sha256') != SHA or pkg != PKG or not player.get('component')):
        raise RuntimeError('Unverified TiviMate 5.3.3 archive or launcher')
    folder = args.output/(args.player.lower()+'-fixture')
    folder.mkdir(exist_ok=True)
    report = {'package': pkg, 'sha256': player['sha256'], 'version': player['version_name'], 'device': launch['device'],
              'fixture_channels': TITLES, 'requested_zaps': 20, 'cut_duration_s': 45, 'status': 'unmeasured'}
    ui = (Scenario if tivi else PlaybackUI)(folder, serial, package=pkg)
    try:
        if tivi:
            accept_terms(ui, player['component'], report)
            report['terms_action'] = 'authorized Accept confirmed via standard app UI on this emulator'
        ui.adb('reverse', f'tcp:{PORT}', f'tcp:{PORT}')
        with fixture() as (evidence, lock):
            def begin():
                return navigate_tivimate(ui, player['component'], report) if tivi else nova_launch(ui,0,evidence,lock,report)
            opened = report['opening'] = begin()
            if opened.get('motion_upper_s') is None:
                raise RuntimeError('Channel A did not display verified full-screen movement')
            try:
                next_key, prev_key = calibrate(ui, report)
                trials = report['zaps'] = []
                for i in range(20):
                    target, key = ('B', next_key) if i % 2 == 0 else ('A', prev_key)
                    start = time.monotonic()
                    ui.adb('shell','input','keyevent',key)
                    seen = observe(ui,start,15,target)
                    trials.append({'n':i+1, 'target':target, 'key':key, **seen})
                    report['zap_summary'] = summarize(trials)
                    if seen['motion_upper_s'] is None:
                        break
            except RuntimeError as err:
                report['zap_blocker'] = str(err)
            baseline = observe(ui, time.monotonic(), 5, 'A')
            if baseline['motion_upper_s'] is None:
                baseline = begin()
            fault = {}
            opts = SimpleNamespace(zaps=0, cut=45, setup_wait=0, next_key='', prev_key='')
            try:
                exercise(opts, ui, fault, evidence, lock, opening=baseline)
            finally:
                report['recovery_test'] = {k:v for k,v in fault.items() if k not in ('zaps','zap_summary')}
            if report.get('zap_summary',{}).get('confirmed') != 20:
                raise RuntimeError('Fewer than 20 independently confirmed channel changes')
        report['status'] = 'passed'
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as err:
        report['status'] = 'incomplete' if report.get('opening') else 'unmeasured'
        report['reason'] = str(err)
        try:
            if tivi:
                controls,_ = visible(ui)
                report['last_screen_controls']=[v for v in controls if len(v)<120][:70]
            else:
                ui.diagnostics(report)
        except (RuntimeError,OSError,subprocess.SubprocessError):
            pass
    finally:
        (folder/'results.json').write_text(json.dumps(report, indent=2)+'\n')
        subprocess.run(['adb', '-s', serial, 'reverse', '--remove', f'tcp:{PORT}'], check=False, timeout=10)
        subprocess.run(['adb', '-s', serial, 'shell', 'am', 'force-stop', pkg], check=False, timeout=10)
    print(json.dumps({k:report.get(k) for k in ('status','reason','zap_summary')},indent=2))


if __name__ == '__main__':
    main()
