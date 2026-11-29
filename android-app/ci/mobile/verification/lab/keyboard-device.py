#!/usr/bin/env python3
"""Retest an installed 7 MOTION LAB APK through Android accessibility and its installed IME."""
import argparse
import contextlib
from installed_apk import installed_digest
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import struct
import sys
import traceback
import subprocess
import threading
import time
import xml.etree.ElementTree as ET

from labui import PACKAGE, adb, isolate_app, label, launch, tap

LAB = "com.manzilionellm.tvking.lab"
CODE = re.compile(r'(?<![A-Z0-9])MK(?::[0-9A-F]{2}){5}(?![0-9A-F:])')
M3U = r'Add an M3U list|Ajouter une liste M3U'
XTREAM = r'^Xtream Codes$'
SUBMIT = r'Load my channels|Charger mes cha'
ERROR = r'Invalid URL|URL invalide|Username and password are required|identifiants sont requis|utilisateur et (?:le )?mot de passe'
FLOAT = r'^(?:floating(?: keyboard)?|(?:clavier )?flottant)$'
MORE = r'more options|all tools|more features|toolbar menu|open tools|show toolbar|fonctionnalit|boîte à outils|menu des outils|grille de fonctionnalités|toolbar.*(?:menu|expand)|access_point.*(?:expand|menu)|toolbar.*toggle'
IME_NEXT = r'\bnext(?: (?:field|key))?\b|\bsuivant(?:e)?\b|key_pos_ime_action|key_action_next|ime_action'
KEY_VIEW = r'(?:main_keyboard|keyboard_view|key_area|key_holder)$'


class Blocked(Exception):
    pass


def rect(node):
    coords = list(map(int, re.findall(r'-?\d+', node.get('bounds', ''))))
    return tuple(coords) if len(coords) == 4 else (0, 0, 0, 0)


def center(box):
    l, t, r, b = box
    return (l+r)//2, (t+b)//2


def inside(point, box):
    x, y = point
    l, t, r, b = box
    return l <= x < r and t <= y < b


def ui():
    import os
    if os.environ.get("SEVEN_ACCESSIBILITY")=="1":
        from labui import tree
        for _ in range(3):
            try:
                return tree()
            except (ET.ParseError, OSError, subprocess.SubprocessError):
                time.sleep(.16)
    remote = '/data/local/tmp/7motion-lab-keyboard.xml'
    for _ in range(3):
        adb('shell', 'rm', '-f', remote)
        try:
            adb('shell', 'uiautomator', 'dump', '--windows', remote, timeout=16)
            return ET.fromstring(adb('shell', 'cat', remote))
        except (ET.ParseError, subprocess.SubprocessError):
            time.sleep(.3)
    raise Blocked('Android did not return an accessibility hierarchy')


def nodes(root, package):
    return [n for n in root.iter('node') if n.get('package') == package and
            n.get('enabled') == 'true' and rect(n)[2] > rect(n)[0] and rect(n)[3] > rect(n)[1]]


def find(root, package, regex, *, ids=False):
    for n in nodes(root, package):
        for value in (n.get('text', ''), n.get('content-desc', ''), n.get('resource-id', '') if ids else ''):
            if re.search(regex, value.strip(), re.I):
                return n
    return None


def until(fn, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            result = fn(ui())
            if result is not None:
                return result
        except (Blocked, ET.ParseError, OSError, subprocess.SubprocessError):
            pass
        time.sleep(.14)
    raise AssertionError('expected UI state did not appear')


def edits(root):
    return [n for n in nodes(root, LAB) if n.get('class') == 'android.widget.EditText']


def focused(root):
    return next((n for n in edits(root) if n.get('focused') == 'true'), None)


def home():
    from normal_input import recover_system_ui
    recover_system_ui()
    adb('shell', 'am', 'force-stop', LAB)
    launch()
    until(lambda r: find(r, LAB, M3U), 45)


def screen_dimensions():
    # Read only the PNG header to measure the real orientation. No pixels are saved.
    png = subprocess.check_output(['adb','exec-out','screencap','-p'], timeout=20)
    if png[:8] != b'\x89PNG\r\n\x1a\n':
        raise Blocked('Android did not produce a display capture')
    return struct.unpack('>II', png[16:24])


def ime_frame(dump):
    for line in dump.splitlines():
        if not re.search(r'(?:\bm?type\s*=\s*ime\b|\bITYPE_IME\b)',line,re.I):continue
        if not re.search(r'\bm?visible\s*=\s*true',line,re.I):continue
        bounds=re.search(r'\bm?frame\s*=\s*\[(-?\d+),\s*(-?\d+)\]\[(-?\d+),\s*(-?\d+)\]',line,re.I)
        if bounds:
            l,t,r,b=map(int,bounds.groups())
            if r>l and b>t and t>0: return (l,t,r,b)
    return None


def keyboard_box(root, ime):
    def from_keys(snapshot):
        keys = [rect(n) for n in nodes(snapshot, ime)
                if re.fullmatch(r'[a-zA-Z]', (n.get('text') or n.get('content-desc') or '').strip())]
        if len(keys) >= 12:
            # Anchor the measured keyboard to its real alphabet keys, including moved floating keyboards.
            return (min(k[0] for k in keys), min(k[1] for k in keys),
                    max(k[2] for k in keys), max(k[3] for k in keys))
        views = [rect(n) for n in nodes(snapshot, ime)
                 if re.search(KEY_VIEW, n.get('resource-id', ''), re.I)]
        if views:
            return min(views, key=lambda box: (box[2]-box[0])*(box[3]-box[1]))
        return None
    stop=time.monotonic()+18
    while time.monotonic()<stop:
        visible=from_keys(root)
        if visible:return visible
        win=adb('shell','dumpsys','window','displays')
        detected=ime_frame(win)
        if detected:return detected
        # A real touchable IME window can have a transparent full-display frame.
        # The input dispatcher exposes its narrower region when Gboard floats.
        desc=adb('shell','dumpsys','input',timeout=15)
        for line in desc.splitlines():
            if 'InputMethod' not in line or 'touchableRegion=' not in line:continue
            region=line.split('touchableRegion=',1)[1].split('], ',1)[0]
            coords=re.match(r'\[(-?\d+),\s*(-?\d+)\]\[(-?\d+),\s*(-?\d+)\]',region)
            if coords:
                l,t,r,b=map(int,coords.groups())
                if r-l>=180 and b-t>=120 and t>0:return l,t,r,b
        time.sleep(.3)
        root=ui()
    raise Blocked('no measurable keyboard keys, IME inset or input region')


def select_float(ime):
    start = ui()
    dock = keyboard_box(start, ime)
    float_button = find(start, ime, FLOAT)
    if float_button is None:
        menu = find(start, ime, MORE, ids=True)
        if menu is None:
            import gboard_pixels as gp
            shot=gp.capture()
            measured=gp.board(shot)
            grid=gp.grid(shot,measured) if measured else None
            if grid is None:
                raise Blocked('the floating keyboard menu could not be identified on screen')
            gp.tap(shot,*grid)
            note('menu Gboard touché',source='quatre carrés visibles')
            time.sleep(.65)
        else:
            tap(menu)
        menu_tree = ui()
        float_button = find(menu_tree, ime, FLOAT)
        if float_button is None:
            modes = find(menu_tree, ime, r'^(keyboard )?modes?$|modes? du clavier')
            if modes is not None:
                tap(modes)
                float_button = find(ui(), ime, FLOAT)
    from gboard_pixels import capture,board,floating_item
    import gboard_pixels as gp
    if float_button is None:
        shot=capture()
        measured=board(shot)
        word=floating_item(shot,measured) if measured else None
        if word is None:
            raise Blocked('floating mode could not be read in the real Gboard menu')
        gp.tap(shot,*word)
        note('mode flottant touché',source='libellé Gboard lu sur la capture')
    else:
        tap(float_button)
    time.sleep(.6)
    floating = keyboard_box(ui(), ime)
    if floating[2]-floating[0] >= (dock[2]-dock[0])*.94:
        shot=capture()
        measured=board(shot)
        if measured:
            sizes=re.findall(r'(\d+)x(\d+)',adb('shell','wm','size'))
            w,h=map(int,sizes[-1])
            if (w>h)!=(shot.width>shot.height):w,h=h,w
            floating=tuple(round(v*(w/shot.width if i%2==0 else h/shot.height)) for i,v in enumerate(measured))
    width = lambda box: box[2] - box[0]
    if width(floating) >= width(dock)*.94 or floating[0] == dock[0] and floating[2] == dock[2]:
        return_docked(ime)
        raise Blocked('floating menu tapped but reduced keyboard width could not be verified')
    return dock, floating


def return_docked(ime):
    tree = ui()
    ctrl = find(tree, ime, FLOAT)
    if ctrl is None:
        menu = find(tree, ime, MORE, ids=True)
        if menu is None:
            return
        tap(menu)
        menu_tree = ui()
        ctrl = find(menu_tree, ime, FLOAT)
        if ctrl is None:
            modes = find(menu_tree, ime, r'^(keyboard )?modes?$|modes? du clavier')
            if modes is not None:
                tap(modes)
                ctrl = find(ui(), ime, r'^standard(?: keyboard)?$|clavier standard')
    if ctrl is not None:
        tap(ctrl)


def ime_next(ime):
    before = until(focused)
    current = ui()
    key = find(current, ime, IME_NEXT, ids=True)
    if key is None:
        # AOSP LatinIME can render all keys in a single canvas. Touching the
        # action key is valid only when Android independently reports NEXT.
        dump = adb('shell', 'dumpsys', 'input_method')
        match = re.search(r'\bmCurAttribute[^\n]*?imeOptions=(0x[0-9a-f]+|[0-9]+)', dump, re.I)
        if not match:
            raise Blocked('no accessible Next key or current Android editor attributes')
        if int(match[1], 0) & 0xff != 5:
            raise AssertionError('Android editor does not request IME_ACTION_NEXT')
        l, t, r, b = keyboard_box(current, ime)
        adb('shell','input','tap',str(int(r-(r-l)*.062)),str(int(b-(b-t)*.1)))
    else:
        tap(key)
    old = (before.get('text'), before.get('hint'), before.get('password'), rect(before))
    after = until(lambda root: (n if (n := focused(root)) is not None and
        (n.get('text'), n.get('hint'), n.get('password'), rect(n)) != old else None))
    return after


def text(s):
    adb('shell','input','text',s)


def click_visible(regex, *, scroll=False, cover=None):
    for _ in range(6 if scroll else 1):
        root = ui()
        n = find(root, LAB, regex)
        if n is not None and (cover is None or not inside(center(rect(n)), cover)):
            tap(n)
            return
        app = nodes(root, LAB)
        if not app: break
        bottom = max(rect(n)[3] for n in app)
        width = max(rect(n)[2] for n in app)
        end = min(bottom-25, cover[1]-15) if cover and cover[0] < width*.12 else bottom-25
        x = max(18, int(width*.08))
        adb('shell','input','swipe',str(x),str(int(end*.84)),str(x),str(int(end*.32)),'360')
    raise AssertionError('control not reachable by touch and scroll: '+regex)


def rotate(index):
    adb('shell','settings','put','system','user_rotation',str(index))
    time.sleep(1)


def fresh_empty():
    adb('shell','pm','clear',LAB)
    isolate_app()
    subprocess.run(['adb','shell','pm','grant',LAB,'android.permission.POST_NOTIFICATIONS'],capture_output=True)
    home()


def form_observed(route):
    from labui import accessibility, hit_visible
    present=edits(ui())
    if present:return present[0]
    opener=until(lambda root: find(root,LAB,route),30)
    for method in ("touch","accessibility"):
        if opener is None:
            continue
        if method=="touch" or not accessibility(opener,"click"):hit_visible(opener)
        try:return until(lambda root: next(iter(edits(root)),None),10)
        except AssertionError:
            opener=find(ui(),LAB,route)
            if opener is None:time.sleep(.45)
    return until(lambda root: next(iter(edits(root)),None),12)


def note(stage,**metadata):
    evidence=Path(sys.argv[2])/'keyboard-steps.jsonl'
    with evidence.open('a') as out:print(json.dumps(dict(stage=stage,**metadata)),file=out)

def clipboard_rotation():
    from normal_input import open_form,wait_result,field_for
    fresh_empty()
    n=until(lambda r:find(r,LAB,CODE.pattern),32)
    code=CODE.search(label(n)).group()
    # The button owns the copy action, while the icon is a nested tooltip.
    candidates=[x for x in nodes(ui(),LAB) if x.get('class')=='android.widget.Button' and CODE.search(label(x))]
    tap(candidates[0] if candidates else n); note('copy button touched',exact_public_format=True)
    open_form('m3u'); note('source sheet shown')
    field=wait_result(lambda r:field_for(r,r'^M3U URL$|^URL M3U$'))
    tap(field);time.sleep(.55)
    for action in ('paste-key','ctrl-v','selection-toolbar-paste'):
        if action=='paste-key':adb('shell','input','keyevent','KEYCODE_PASTE')
        elif action=='ctrl-v':adb('shell','input','keycombination','KEYCODE_CTRL_LEFT','KEYCODE_V')
        else:
            f=wait_result(lambda r:field_for(r,r'^M3U URL$|^URL M3U$'));x,y=center(rect(f))
            adb('shell','input','swipe',str(x),str(y),str(x),str(y),'800')
            option=until(lambda r: next((z for z in r.iter('node') if re.fullmatch(r'Paste|Coller',label(z).strip(),re.I)),None),5)
            tap(option)
        try:
            until(lambda r:next((f for f in edits(r) if f.get('text')==code),None),5);break
        except AssertionError:pass
    else:raise AssertionError('no input field contained the exact code after Paste')
    note('exact code present in M3U field',input=action)
    rotate(1)
    until(lambda r:next((f for f in edits(r) if f.get('text')==code),None),15)
    w,h=screen_dimensions()
    if w<=h:raise AssertionError('landscape not observed')
    note('code retained in landscape');rotate(0)
    until(lambda r:next((f for f in edits(r) if f.get('text')==code),None),15)
    note('code retained after return to portrait')
    return {'copy_paste_exact':True,'landscape_retained':True,'portrait_retained':True}

def support():
    home()
    click_visible(r'^(?:Assistance|Support)$')
    for pattern in (r'Instant message|Message instantané', r'Phone call|Appel téléphonique'):
        until(lambda root: find(root, LAB, pattern))
    # Do not send a support message or place a call.
    adb('shell','input','keyevent','KEYCODE_BACK')
    until(lambda root: find(root, LAB, M3U))
    return {'support_choices': 2, 'returned_to_home': True}


def fill(form, floating, ime, example):
    from normal_input import open_form,wait_result,labelled_field
    if floating:rotate(0)
    fresh_empty()
    open_form(form)
    label0=r'^M3U URL$|^URL M3U$' if form=='m3u' else r'^Xtream server$|^Serveur Xtream$'
    def field0():return wait_result(lambda r:labelled_field(r,label0),18)
    tap(field0())
    start=time.monotonic()
    try:
        old=keyboard_box(ui(),ime)
    except Blocked:
        from normal_input import recover_system_ui
        recover_system_ui()
        # Some Android keyboards offer an introductory panel on first focus.
        popup=find(ui(),ime,r'^(?:got it|compris|OK|continue|continuer)$')
        if popup is not None:
            tap(popup)
        tap(field0())
        time.sleep(.5)
        old=keyboard_box(ui(),ime)
    note(form+'.keyboard-at-open',floating_requested=floating,bounds=old)
    if floating:
        if old[2]-old[0]<example*.80:
            return_docked(ime);time.sleep(.7)
        dock,active=select_float(ime)
        note(form+'.float-width-verified',docked=dock,floating=active)
    else:
        dock=active=old
        if (dock[2]-dock[0])<example*.80:raise Blocked('full-width keyboard not visible')
    # This field deliberately fails URL validation. The valid controlled URLs
    # are exercised by the separate normal catalogue import scenarios.
    data='sevenlab'
    def contains_value(n, expected):
        return n.get('text') == expected or n.get('content-desc') == expected
    def type_visible_or_android(expected):
        first=find(ui(),ime,'^'+re.escape(expected[0])+'$')
        if first is None:
            text(expected)
            return 'Android input events'
        for letter in expected:
            key=until(lambda r: find(r,ime,'^'+re.escape(letter)+'$'),6)
            tap(key)
        return 'touched visible Android keyboard keys'
    editor=None
    try:
        tap(field0());time.sleep(.45)
        method=type_visible_or_android(data)
        note(form+'.saisie-envoyee',method=method)
        wait_result(lambda r:next((x for x in edits(r) if contains_value(x,data)),None))
        note(form+'.typed',floating=floating)
        left,top,right,bottom=active
        entry=next((x for x in edits(ui()) if contains_value(x,data)),None)
        if entry is None or inside(center(rect(entry)),active):raise AssertionError('edited field covered by the measured keyboard')
        nxt=ime_next(ime)
        note(form+'.next',floating=floating,field_changed=True)
        if form=='xtream':
            text('LABuser')
            nxt=ime_next(ime)
            if nxt.get('password')!='true':raise AssertionError('Next did not reach the password')
            text('LABpass')
            ime_next(ime)
        note(form+'.next-complete',floating=floating,count=3 if form=='xtream' else 1)
        text('LABname')
        wait_result(lambda r:next((x for x in edits(r) if x.get('text')=='LABname'),None))
        def intact(root):
            inputs=edits(root)
            values={v for f in inputs for v in (f.get('text'),f.get('content-desc'))}
            if data not in values or 'LABname' not in values:return None
            if form=='xtream' and ('LABuser' not in values or not any(f.get('password')=='true' and len(f.get('text',''))==7 for f in inputs)):return None
            return True
        rotate(1)
        until(intact,20)
        w,h=screen_dimensions()
        if w<=h:raise AssertionError('landscape not observed')
        rotate(0)
        until(intact,20)
        note(form+'.typed-values-survived-rotation',floating=floating)
        tap(field0())
        active=keyboard_box(ui(),ime)
        click_visible(SUBMIT,scroll=True,cover=active)
        until(lambda r:find(r,LAB,ERROR),25)
        note(form+'.submit',floating=floating,validation_message_seen=True)
        return dict(edited_field_accessible=True,visible_submit_activated=True,rotation_retained=True,
                    next_actions=3 if form=='xtream' else 1,docked_key_bounds=dock,test_key_bounds=active)
    finally:
        rotate(0)
        if floating:
            try:return_docked(ime)
            except (Blocked,AssertionError,TimeoutError):pass


def manual_during_outage():
    import tempfile
    from normal_input import open_form,enter_actual,wait_result,find as fieldlabel
    from media_fixture import Fixture,PORT,BASE,witness
    from labui import hit_visible,accessibility,open_fixture_group,clear_playback_intros,postpone_optimizer
    from native_capture import AndroidCapture,MissingCapture
    fresh_empty()
    with tempfile.TemporaryDirectory() as root, Fixture(Path(root)) as fixture:
        adb('reverse',f'tcp:{PORT}',f'tcp:{PORT}')
        try:
            open_form('m3u');enter_actual('m3u',[BASE+'/catalog/2.m3u'])
            btn=wait_result(lambda r:fieldlabel(r,SUBMIT),15)
            tap(btn);start=time.monotonic()
            deadline=start+42
            while time.monotonic()<deadline and not any(ev['source']=='catalog-2' for ev in fixture.events):time.sleep(.2)
            if not any(ev['source']=='catalog-2' for ev in fixture.events):raise AssertionError('controlled personal server did not receive the list request')
            note('panel-offline.personal-source-fetched')
            deadline=time.monotonic()+50
            chosen=None
            while time.monotonic()<deadline:
                postpone_optimizer()
                root=ui()
                candidate=next((n for n in nodes(root,LAB) if n.get('clickable')=='true' and re.search(r'\bLAB00000A\b',label(n),re.I)),None)
                if candidate is not None:chosen=candidate;break
                try:
                    chosen=open_fixture_group('LABGROUP000',r'LAB00000A');break
                except TimeoutError:pass
            if chosen is None:raise AssertionError('controlled channel was absent from the visible catalogue')
            note('panel-offline.personal-channel-selectable')
            hit_visible(chosen,dock=True);clear_playback_intros(3)
            previous=None;end=time.monotonic()+42;capture=AndroidCapture(lambda *a,**k:None)
            while time.monotonic()<end:
                try:mark=witness(capture.sample())
                except MissingCapture:previous=None;continue
                if mark and mark[0]=='A' and previous and previous[0]=='A' and mark[1]!=previous[1]:
                    return dict(provider_get=True,selectable_personal_channel=True,advancing_visible_counters=[previous[1],mark[1]],panel_connectivity='blocked')
                previous=mark
            raise AssertionError('no advancing personal video measured before deadline')
        finally:adb('reverse','--remove',f'tcp:{PORT}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('apk',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    if PACKAGE != LAB: raise ValueError('This suite requires the separate LAB package')
    apk_hash = hashlib.sha256(args.apk.read_bytes()).hexdigest()
    paths = adb('shell','pm','path',LAB).splitlines()
    if len(paths) != 1: raise ValueError('The installed LAB must be the single delivered APK')
    installed_hash = installed_digest(LAB)
    if installed_hash != apk_hash: raise ValueError('installed bytes differ from the supplied APK')
    # The dedicated emulator is already rooted by the LAB runner.
    isolate_app()
    # Keyboard geometry is measured without a notification-permission sheet.
    subprocess.run(['adb','shell','pm','grant',LAB,'android.permission.POST_NOTIFICATIONS'],capture_output=True)
    adb('shell', 'settings', 'put', 'secure', 'immersive_mode_confirmations', 'confirmed')
    ime = adb('shell','settings','get','secure','default_input_method').split('/')[0]
    width = int(re.findall(r'(\d+)x\d+',adb('shell','wm','size'))[-1])
    changes = [('system','accelerometer_rotation','0'),('system','user_rotation','0'),
               ('secure','show_ime_with_hard_keyboard','1')]
    result = {'apk_sha256':apk_hash,'package':LAB,'ime':ime,'screen_width_px':width,'cases':[]}
    args.output.mkdir(parents=True,exist_ok=True)
    report = args.output/'keyboard-support.json'
    def run(name,fn):
        row={'name':name}
        try: row.update(fn()); row['status']='PASS'
        except Blocked as e: row.update(status='BLOCKED',reason=str(e))
        except Exception as e:
            row['last_methods']=[x.name+'@'+str(x.lineno) for x in traceback.extract_tb(e.__traceback__)[-5:]]
            row.update(status='FAIL',reason=str(e) if isinstance(e,AssertionError) else type(e).__name__)
        if row['status']!='PASS':
            # Hints to distinguish missing IME semantics from a mistimed input; never record field content.
            try:
                hierarchy=ui()
                row['ime_node_count']=len(nodes(hierarchy,ime))
                row['field_count']=len(edits(hierarchy))
                row['real_focused_field']=focused(hierarchy) is not None
                desc=adb('shell','dumpsys','window','displays')
                row['ime_bounds_reported']=ime_frame(desc)
                # All accounts, route names and form values in this AVD are synthetic.
                shot=args.output/('clavier-'+name+'.png')
                with shot.open('wb') as f:
                    subprocess.run(['adb','exec-out','screencap','-p'],stdout=f,timeout=18,check=True)
                details=adb('shell','dumpsys','input_method')
                row['android_ime_state']=[line.strip()[:350] for line in details.splitlines() if re.search(r'mInputShown=|mShowRequested=|mImeWindowVis=|mCurFocusedWindow=',line)][:12]
                row['sampled_ime_insets']=[line.strip()[:450] for line in desc.splitlines()
                     if re.search(r'(?:mType=ime\b|ITYPE_IME)',line,re.I)][:4]
            except Exception:pass
            from screen_audit import snapshot,forensic_state
            row['public_ui']=snapshot()
            try: row['windows']=forensic_state()
            except (ET.ParseError,OSError,subprocess.SubprocessError): pass
        result['cases'].append(row)
        report.write_text(json.dumps(result,indent=2)+'\n')
        print(name,row['status'],flush=True)
    with contextlib.ExitStack() as restore:
        for scope,key,value in changes:
            prior=adb('shell','settings','get',scope,key)
            restore.callback(adb,'shell','settings',*(['delete',scope,key] if prior=='null' else ['put',scope,key,prior]))
            adb('shell','settings','put',scope,key,value)
        note('AVD',width=width)
        case=os.environ.get('SEVEN_KEYBOARD_CASE','all')
        if case in ('all','support'):
            run('support and Android Back',support)
            run('device code clipboard and rotation',clipboard_rotation)
        if case in ('all','personal'):
            run('personal import during panel outage',manual_during_outage)
        rotate(0)
        current_component = adb('shell','settings','get','secure','default_input_method')
        enabled = adb('shell','ime','list','-s').splitlines()
        float_ime = next((comp for comp in enabled if comp.startswith(('com.google.android.inputmethod.latin/', 'com.samsung.android.honeyboard/'))), current_component)
        for floating in (False,True):
            tested = ime
            if floating and float_ime != current_component:
                # Use a real preinstalled, enabled keyboard; never install third-party IMEs.
                adb('shell','ime','set',float_ime)
                restore.callback(adb,'shell','ime','set',current_component)
                tested = float_ime.split('/')[0]
            result['floating_ime' if floating else 'docked_ime'] = tested
            for form in ('m3u','xtream'):
                geometry='floating' if floating else 'docked'
                if case not in ('all', f'{form}-{geometry}'):continue
                run(f"{form}.{geometry}",lambda f=form,k=floating:fill(f,k,tested,width))
    if not result['cases']:raise ValueError('No selected keyboard case')
    codes={row['status'] for row in result['cases']}
    return 1 if 'FAIL' in codes else 2 if 'BLOCKED' in codes else 0


if __name__ == '__main__':
    raise SystemExit(main())
