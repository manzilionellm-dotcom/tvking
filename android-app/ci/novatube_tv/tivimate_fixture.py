#!/usr/bin/env python3
"""Essai TiviMate 5.3.3 sur émulateur TV36 jetable. Transmission explicite du consentement requise."""

import argparse
import csv
import io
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
from PIL import Image, ImageOps

from channel_failure_benchmark import PORT, PLAYLIST, Scenario, PlaybackUI, TITLES, exercise, fixture, launch as nova_launch, observe, read_marker, summarize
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


def rendered_controls(data):
    """Normalise les lignes de focus inversées avant reconnaissance des libellés TV."""
    with Image.open(io.BytesIO(data)) as original:
        gray=original.convert('L')
    small=gray.resize((gray.width//4, gray.height//4))
    padded=Image.new('L',(small.width+2,small.height+2))
    padded.paste(small.point(lambda v: 255 if v>170 else 0),(1,1))
    pix=padded.load()
    for y in range(1,small.height+1):
        for x in range(1,small.width+1):
            if pix[x,y]!=255: continue
            seen=[(x,y)]; pix[x,y]=0; left=right=x; top=bottom=y
            for ax,ay in seen:
                left=min(left,ax);right=max(right,ax);top=min(top,ay);bottom=max(bottom,ay)
                for nx,ny in ((ax-1,ay),(ax+1,ay),(ax,ay-1),(ax,ay+1)):
                    if pix[nx,ny]==255:
                        pix[nx,ny]=0;seen.append((nx,ny))
            if right-left<17 or bottom-top<4 or bottom-top>26: continue
            rect=((left-1)*4,(top-1)*4,right*4,bottom*4)
            gray.paste(ImageOps.invert(gray.crop(rect)),rect)
    buf=io.BytesIO();gray.save(buf,format='PNG')
    tsv=subprocess.check_output(['tesseract','stdin','stdout','--psm','11','tsv'],input=buf.getvalue(),
                                stderr=subprocess.DEVNULL,timeout=10).decode()
    grouped={}
    for q in csv.DictReader(io.StringIO(tsv),delimiter='\t'):
        if not (q.get('text') or '').strip(): continue
        key=tuple(q[k] for k in ('block_num','par_num','line_num'))
        x,y,w,h=[int(q[k]) for k in ('left','top','width','height')]
        grouped.setdefault(key,[]).append((q['text'],x,y,x+w,y+h))
    return {normalize(' '.join(t[0] for t in line)):
            ((min(t[1] for t in line)+max(t[3] for t in line))//2,
             (min(t[2] for t in line)+max(t[4] for t in line))//2) for line in grouped.values()}


def remote_choice(ui, marker, screen, focus, trace):
    """Relie un libellé visible au focus TV avec les flèches ou avec un toucher sur sa ligne."""
    point=screen.get(marker)
    if point is None: return False
    if focus is not None:
        pos=box(focus)
        bounds=list(map(int,re.findall(r'\d+',focus.get('bounds',''))))
        if pos and len(bounds)==4 and bounds[0]<=point[0]<=bounds[2] and bounds[1]<=point[1]<=bounds[3]:
            ui.adb('shell','input','keyevent','KEYCODE_DPAD_CENTER')
            trace.append({'label':marker,'input':'OK on visibly focused matching rectangle'})
            return True
    ui.adb('shell','input','tap',*map(str,point))
    trace.append({'label':marker,'input':'visible control tap'})
    return True


def activate(ui, label, trace):
    # Sur la TV, le toucher peut seulement donner le focus. OK est réservé au libellé désigné.
    previous=None; stationary=0
    for step in range(14):
        controls,focus,_=native_controls(ui)
        matches=controls.get(label,[])
        if len(matches)!=1: raise RuntimeError(f'No unique accessible control for {label}')
        target=matches[0]
        if focus is target or (focus is not None and (focus in list(target.iter()) or
                (target in list(focus.iter()) and len(list(focus.iter()))<=5))):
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


def initial_guide_frame(ui,start):
    """Le guide TiviMate 5.3.3 en 720p affiche la vignette du canal dans son rectangle supérieur gauche."""
    evidence={'first_preview_s':None,'moving_preview_s':None,'first_fullscreen_s':None,'moving_fullscreen_s':None}
    prior={'preview':None,'fullscreen':None}
    while time.monotonic()<start+6:
        data=ui.adb('exec-out','screencap','-p',binary=True,timeout=6)
        with Image.open(io.BytesIO(data)) as frame:
            if frame.size!=(1280,720): raise RuntimeError('Unexpected guide dimensions')
            for name,img in [('fullscreen',frame),('preview',frame.crop((22,16,447,256)))]:
                ch,value=read_marker(img)
                elapsed=round(time.monotonic()-start,3)
                if ch!='A': prior[name]=None;continue
                if evidence['first_'+name+'_s'] is None: evidence['first_'+name+'_s']=elapsed
                if prior[name] is not None and 0<(value-prior[name])%(1<<20)<(1<<19):
                    evidence['moving_'+name+'_s']=elapsed
                    return evidence
                prior[name]=value
    return evidence


def navigate_tivimate(ui, component, report, evidence, lock):
    trace = report.setdefault('remote_actions', [])
    shots = report.setdefault('wizard_screens', [])
    typed = False
    last, unchanged, type_attempts = None, 0, 0
    url_field_expected = False
    paste_attempts=0
    source_visits=0
    next_attempts=0
    form_loops=0
    ui.adb('shell', 'am', 'start', '-n', component)
    for _ in range(48):
        ctrls,focus,editors = native_controls(ui)
        public,editor = visible(ui)
        screenshot=ui.adb('exec-out','screencap','-p',binary=True)
        for label,point in rendered_controls(screenshot).items():
            public.setdefault(label,point)
        layout = ' '.join(public)
        labels = list(public) + list(ctrls)
        report['last_screen_controls'] = [v for v in labels if len(v)<120][:70]
        with lock:
            gets = sum(evidence.get('playlist_gets', {}).values())
            delivered = dict(evidence['delivered'])
        shots.append({'native':list(ctrls)[:35], 'visible':list(public)[:32], 'focus_xy':box(focus),
                      'editors':len(editors), 'local_playlist_requests':gets, 'segments':delivered})
        if len(shots) <= 35:
            (Path(report['diagnostic_folder'])/f'wizard-{len(shots):02d}.png').write_bytes(
                screenshot)
        if 'terms of use' in public and 'accept' in public:
            raise RuntimeError('Unexpected return to terms after authorized acceptance')
        if any(s in layout for s in ('subscribe to premium', 'sign in to your account', 'payment method')):
            raise RuntimeError('Account or purchase screen reached; no further action')
        type_picker = 'playlist type' in public and ('xtream codes' in public or 'stalker portal' in public)
        if type_picker:
            if 'm3u playlist' in ctrls:
                activate(ui,'m3u playlist',trace)
            elif type_attempts < 4:
                # Cette feuille choisit uniquement le format. Vérifier le formulaire suivant avant de saisir l'URL.
                if type_attempts:
                    ui.adb('shell','input','keyevent','KEYCODE_DPAD_UP' if type_attempts<3 else 'KEYCODE_DPAD_DOWN')
                ui.adb('shell','input','keyevent','KEYCODE_DPAD_CENTER')
                trace.append({'action':'inspect focused playlist-type option', 'n':type_attempts+1})
            else:
                raise RuntimeError('Playlist-type selector did not lead to an M3U form')
            type_attempts += 1
            time.sleep(.6)
            continue
        sources=('paste from clipboard' in layout or 'select local playlist' in layout) and 'm3u playlist' in layout
        if sources:
            source_visits+=1
            url_seen=('channels m3u' in layout or ('127' in layout and '18471' in layout))
            # Une URL copiée avec l'API Android ordinaire. Le collage est déclenché dans TiviMate même.
            if not paste_attempts and not typed:
                ui.adb('shell','am','start','-W','-n','test.qa.fixtureclip/.Copy')
                time.sleep(1.0)
                ui.adb('shell','input','keyevent','KEYCODE_DPAD_UP')
                ui.adb('shell','input','keyevent','KEYCODE_DPAD_DOWN')
                ui.adb('shell','input','keyevent','KEYCODE_DPAD_CENTER')
                trace.append({'action':'normal Paste from clipboard in confirmed M3U source form'})
                paste_attempts+=1;time.sleep(.6);continue
            if (url_seen or typed or (paste_attempts and next_attempts<2)) and next_attempts<5:
                # The verified 720p source form has a separate Next column. The right-arrow focuses it.
                if 'next' in public and next_attempts%2==0:
                    remote_choice(ui,'next',public,focus,trace)
                else:
                    ui.adb('shell','input','keyevent','KEYCODE_DPAD_UP')
                    ui.adb('shell','input','keyevent','KEYCODE_DPAD_RIGHT')
                    ui.adb('shell','input','keyevent','KEYCODE_DPAD_CENTER')
                next_attempts+=1
                trace.append({'action':'submit M3U source using right-hand Next', 'url_visible':url_seen})
                time.sleep(.8);continue
            if source_visits<11:
                if not remote_choice(ui,'enter url',public,focus,trace):
                    ui.adb('shell','input','keyevent','KEYCODE_DPAD_LEFT')
                    ui.adb('shell','input','keyevent','KEYCODE_DPAD_UP')
                    ui.adb('shell','input','keyevent','KEYCODE_DPAD_UP')
                    ui.adb('shell','input','keyevent','KEYCODE_DPAD_CENTER')
                url_field_expected=True;typed=False;next_attempts=0
                time.sleep(.4);continue
            raise RuntimeError('Local M3U source was not accepted using clipboard or normal URL dialog')
        if gets or ('playlist is processed' in layout) or ('playlist name' in layout): typed=True
        if not typed and any(marker in layout for marker in ('username','password','mac address','portal address')):
            ui.adb('shell','input','keyevent','KEYCODE_BACK')
            url_field_expected=False
            time.sleep(.5)
            continue
        # Les noms du guide peuvent avoir un numéro ou des données EPG après le titre.
        is_A = lambda v: re.search(r'\bbe\b.*\bmire\b.*\bhd\b', v) is not None
        row = next((v for v in ctrls if is_A(v)), None)
        visual_row = next((v for v in public if is_A(v)), None)
        if row or visual_row:
            if row:
                t=activate(ui,row,trace)
            else:
                t=time.monotonic();remote_choice(ui,visual_row,public,focus,trace)
            selection=initial_guide_frame(ui,t)
            report['first_selection']=selection
            if selection['moving_fullscreen_s'] is not None:
                return {'first_visible_upper_s':selection['first_fullscreen_s'],
                        'motion_upper_s':selection['moving_fullscreen_s'],'opening_metric':'channel selection dispatch to full-screen motion'}
            # Le premier choix peut ouvrir une prévisualisation. Ne valider que si le guide ou un segment A le confirme.
            with lock: a_segments = evidence['delivered']['A']
            after,_,_ = native_controls(ui)
            if a_segments or any(is_A(v) for v in after) or visual_row:
                confirmation=time.monotonic();ui.adb('shell','input','keyevent','KEYCODE_DPAD_CENTER')
                report['first_selection']['time_until_fullscreen_confirmation_s']=round(confirmation-t,3)
                again=observe(ui,confirmation,16,'A')
                if again['motion_upper_s'] is not None:
                    return again|{'opening_metric':'full-screen confirmation dispatch to verified motion'}
            raise RuntimeError('Guide selected A but full-screen video movement was not confirmed')
        if not typed and (editors or editor or (url_field_expected and ('enter url' in layout or 'done' in layout))) and (url_field_expected or 'url' in layout or 'address' in layout):
            if editors and not any(n.get('focused')=='true' for n in editors):
                pos=box(editors[0]);ui.adb('shell','input','tap',str(int(pos[0])),str(int(pos[1])))
            ui.adb('shell','input','text',PLAYLIST)
            ui.adb('shell','input','keyevent','KEYCODE_ENTER');time.sleep(.6)
            typed = True; url_field_expected=False
            trace.append({'action':'enter local fixture URL'})
            continue
        if url_field_expected and not typed:
            form_loops+=1
            if form_loops>=3:
                ui.adb('shell','input','keyevent','KEYCODE_BACK')
                url_field_expected=False
        options = (('done','finish','save playlist','next','ok','got it','all channels','tv guide','channels','live tv')
                   if typed else ('add playlist','add your playlist','enter url','playlist url','m3u url','done','next','ok'))
        choice = next((v for v in options if v in ctrls or v in public),None)
        event = (choice, tuple(sorted(ctrls)), gets, bool(delivered['A']))
        unchanged = unchanged+1 if last==event else 0; last=event
        if gets and delivered['A'] and not (row or visual_row):
            post=observe(ui,time.monotonic(),3,'A')
            if post['motion_upper_s'] is not None:
                return post|{'opening_metric':'post-wizard verified playback; excluded from selection timing'}
        if unchanged>4: raise RuntimeError('Wizard made no further progress: '+str(choice))
        if choice:
            if choice in ctrls and unchanged<2:
                try: activate(ui,choice,trace)
                except RuntimeError:
                    if choice not in public: raise
                    ui.adb('shell','input','tap',*map(str,public[choice]))
                    trace.append({'input':'visible playlist-control fallback','label':choice})
            elif choice in public:
                remote_choice(ui,choice,public,focus,trace)
            if choice in ('enter url','playlist url','m3u url'):
                url_field_expected=True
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


def live_guide(ui, target, report):
    serial = report.setdefault('guide_entries',[])
    initiated=time.monotonic()
    channel = 'be mire hd' if target=='A' else 'fr mire fhd'
    # BACK ramène au guide en mode lecture. Inspecter le guide avant de viser une chaîne.
    for event in ('KEYCODE_BACK','KEYCODE_DPAD_LEFT','KEYCODE_DPAD_CENTER'):
        ui.adb('shell','input','keyevent',event)
        time.sleep(.45)
        screen,_=visible(ui)
        png=ui.adb('exec-out','screencap','-p',binary=True)
        for label,point in rendered_controls(png).items(): screen.setdefault(label,point)
        if 'be mire hd' in screen and 'fr mire fhd' in screen: break
        if 'tv guide' in screen or 'preview' in screen:
            key='tv guide' if 'tv guide' in screen else 'preview'
            ui.adb('shell','input','tap',*map(str,screen[key]))
    else: raise RuntimeError('Guide was not visible, no channel selection dispatched')
    ctrls,focus,_=native_controls(ui)
    position=box(focus)
    point=screen[channel]
    started=time.monotonic()
    serial.append({'target':target,'guide_open_s':round(started-initiated,3),
                   'focus':position,'point':point})
    if position and abs(point[1]-position[1])<110:
        if abs(point[1]-position[1])>18:
            ui.adb('shell','input','keyevent','KEYCODE_DPAD_DOWN' if point[1]>position[1] else 'KEYCODE_DPAD_UP')
        ui.adb('shell','input','keyevent','KEYCODE_DPAD_CENTER')
    else:
        ui.adb('shell','input','tap',*map(str,point))
    # Ce guide peut d'abord activer la vignette du canal. La confirmation plein écran fait partie du temps total.
    time.sleep(.35)
    ui.adb('shell','input','keyevent','KEYCODE_DPAD_CENTER')
    return started


def tivi_switch(ui,target,mode,report):
    first=target=='A'
    if mode=='guide':
        start=live_guide(ui,target,report)
    else:
        seq={
            'number':('KEYCODE_1' if first else 'KEYCODE_2',),
            'number_ok':('KEYCODE_1' if first else 'KEYCODE_2','KEYCODE_ENTER'),
            'down_ok':('KEYCODE_DPAD_UP' if first else 'KEYCODE_DPAD_DOWN','KEYCODE_DPAD_CENTER'),
            'up_ok':('KEYCODE_DPAD_DOWN' if first else 'KEYCODE_DPAD_UP','KEYCODE_DPAD_CENTER'),
            'dpad_up':('KEYCODE_DPAD_DOWN' if first else 'KEYCODE_DPAD_UP',),
        }[mode]
        start=time.monotonic()
        for i,k in enumerate(seq):
            if i: time.sleep(.25)
            ui.adb('shell','input','keyevent',k)
    result=observe(ui,start,18,target)
    return result|{'gesture':mode,'clock':'guide row-selection initiation to fullscreen motion' if mode=='guide' else 'first remote key dispatch to fullscreen motion'}


def tivi_calibrate(ui,report,evidence,lock):
    trace=report['remote_calibration']=[]
    for mode in ('number','number_ok','down_ok','up_ok','guide','dpad_up'):
        for target in ('B','A'):
            with lock: before=dict(evidence['delivered'])
            trial={'mode':mode,'target':target}
            trace.append(trial)
            try: seen=tivi_switch(ui,target,mode,report)
            except RuntimeError as err: trial['reason']=str(err); break
            with lock: trial['extra_segments']={n:evidence['delivered'][n]-before[n] for n in before}
            trial['confirmed']=seen['motion_upper_s'] is not None
            if not trial['confirmed']:
                png=ui.adb('exec-out','screencap','-p',binary=True)
                name=f'pilot-{mode}-{target}.png'
                (Path(report['diagnostic_folder'])/name).write_bytes(png)
                trial['screen']=list(rendered_controls(png))[:35]
                break
        else: return mode
        if observe(ui,time.monotonic(),3,'A')['motion_upper_s'] is None:
            try: tivi_switch(ui,'A','guide',report)
            except RuntimeError: pass
    raise RuntimeError('Numeric keys, arrows and explicit guide selection did not confirm both A and B')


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
              'fixture_channels': TITLES, 'diagnostic_folder':str(folder), 'requested_zaps': 20, 'cut_duration_s': 45, 'status': 'unmeasured'}
    ui = (Scenario if tivi else PlaybackUI)(folder, serial, package=pkg)
    try:
        if tivi:
            accept_terms(ui, player['component'], report)
            report['terms_action'] = 'authorized Accept confirmed via standard app UI on this emulator'
        ui.adb('reverse', f'tcp:{PORT}', f'tcp:{PORT}')
        with fixture() as (evidence, lock):
            def begin():
                return navigate_tivimate(ui, player['component'], report, evidence, lock) if tivi else nova_launch(ui,0,evidence,lock,report)
            opened = report['opening'] = begin()
            if opened.get('motion_upper_s') is None:
                raise RuntimeError('Channel A did not display verified full-screen movement')
            try:
                if tivi:
                    gesture=tivi_calibrate(ui,report,evidence,lock)
                    report['zap_gesture']=gesture
                else:
                    next_key, prev_key = calibrate(ui, report)
                trials = report['zaps'] = []
                for i in range(20):
                    target='B' if i%2==0 else 'A'
                    if tivi:
                        key=gesture
                        seen=tivi_switch(ui,target,gesture,report)
                    else:
                        key=next_key if target=='B' else prev_key
                        start = time.monotonic()
                        ui.adb('shell','input','keyevent',key)
                        seen=observe(ui,start,15,target)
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
