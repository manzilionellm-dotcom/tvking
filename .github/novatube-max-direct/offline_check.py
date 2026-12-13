"""Vérifie une vraie mise à jour Android, sans modifier la configuration de l'APK."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from xml.etree import ElementTree as ET

PKG = 'com.sevenmotion.novatube.tv'
OUT = Path(os.environ['SMOKE_OUT'])
OUT.mkdir(parents=True, exist_ok=True)
result = {'package': PKG, 'environment': 'Android 14 émulé, mode avion',
          'final_sha256': os.environ['FINAL_SHA'], 'passed': False}


def command(*args, check=True, timeout=90):
    value = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, timeout=timeout)
    if check and value.returncode:
        raise RuntimeError(f'{args[0]} a échoué ({value.returncode})')
    return value.stdout


def adb(*args, **kw):
    return command('adb', *args, **kw)


def package_state(label):
    raw = adb('shell', 'dumpsys', 'package', PKG)
    (OUT / f'{label}-package.txt').write_text(raw)
    values = {}
    for name in ('userId', 'firstInstallTime', 'lastUpdateTime', 'versionCode', 'versionName'):
        # Android 14 nomme cette identité appId dans dumpsys ; les anciennes
        # versions l'appelaient userId. La comparaison porte sur la même valeur.
        field = r'(?:userId|appId)' if name == 'userId' else name
        match = re.search(r'(?m)^\s*' + field + r'=([^\r\n]+)', raw)
        if not match:
            raise RuntimeError(f'État Android incomplet : {name}')
        values[name] = match.group(1).strip().split(' ')[0] if name == 'versionCode' else match.group(1).strip()
    return values


def snapshot(label):
    adb('shell', 'uiautomator', 'dump', '/sdcard/release-smoke.xml', timeout=90)
    text = adb('shell', 'cat', '/sdcard/release-smoke.xml')
    (OUT / f'{label}-ui.xml').write_text(text)
    # Le premier rendu du compositeur virtuel peut dépasser 20 secondes.
    # Comme dans le banc galerie existant, seules ces lectures sont réessayées :
    # aucune installation et aucun geste utilisateur ne l'est silencieusement.
    for capture_attempt in range(3):
        try:
            data = subprocess.run(['adb', 'exec-out', 'screencap', '-p'],
                                  stdout=subprocess.PIPE, check=True, timeout=45).stdout
            if not data.startswith(b'\x89PNG\r\n\x1a\n') or not data.endswith(bytes.fromhex('0000000049454e44ae426082')):
                raise RuntimeError('Capture PNG incomplète')
            (OUT / f'{label}.png').write_bytes(data)
            break
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError, RuntimeError):
            if capture_attempt == 2:
                raise
            time.sleep(1)
    return ET.fromstring(text)


def labels(tree):
    return '\n'.join(' '.join([node.attrib.get('text', ''), node.attrib.get('content-desc', '')])
                     for node in tree.iter('node'))


def device_code_digest(text):
    # La preuve garde l'empreinte du code d'appareil synthétique, pas sa valeur.
    code = re.search(r'MK\s*:?\s*(?:[0-9A-Fa-f]{2}\s*:\s*){4,5}[0-9A-Fa-f]{2}', text)
    return hashlib.sha256(re.sub(r'\s', '', code.group(0)).upper().encode()).hexdigest() if code else None


def launch(label):
    adb('shell', 'am', 'force-stop', PKG)
    component_lines = adb('shell', 'cmd', 'package', 'resolve-activity', '--brief', PKG).splitlines()
    components = [line.strip() for line in component_lines if line.strip().startswith(PKG + '/')]
    if len(components) != 1:
        raise RuntimeError('Activité de lancement non résolue')
    log = adb('shell', 'am', 'start', '-W', '-n', components[0])
    (OUT / f'{label}-launch.txt').write_text(log)
    if 'Status: ok' not in log:
        raise RuntimeError('Android ne confirme pas le lancement')
    # Attendre une interface de l'app, et non le seul écran de démarrage.
    tree = None
    for attempt in range(8):
        time.sleep(3)
        tree = snapshot(f'{label}-{attempt}')
        content = labels(tree)
        if re.search(r'M3U|Xtream|Vérifier mon accès|Check my access', content, re.I):
            break
    else:
        raise RuntimeError('Aucun contrôle utilisable du lecteur visible après lancement')
    pid = adb('shell', 'pidof', PKG).strip()
    if not pid:
        raise RuntimeError('Le processus de l’application est absent')
    return tree, content, components[0]


def check_form(tree):
    candidates = [n for n in tree.iter('node') if 'm3u' in (n.attrib.get('text', '') + ' ' + n.attrib.get('content-desc', '')).lower()
                  and n.attrib.get('clickable') == 'true']
    if not candidates:
        return {'opened': False, 'reason': 'Bouton M3U non exposé comme cliquable'}
    node = min(candidates, key=lambda n: len(n.attrib.get('content-desc', '') + n.attrib.get('text', '')))
    coordinates = re.findall(r'\d+', node.attrib.get('bounds', ''))
    if len(coordinates) != 4:
        return {'opened': False, 'reason': 'Coordonnées du bouton absentes'}
    x1, y1, x2, y2 = map(int, coordinates)
    adb('shell', 'input', 'tap', str((x1+x2)//2), str((y1+y2)//2))
    time.sleep(2)
    form = snapshot('111-m3u-form')
    fields = [n for n in form.iter('node') if n.attrib.get('class') == 'android.widget.EditText']
    opened = bool(fields) or bool(re.search(r'https?://|URL|address|adresse', labels(form), re.I))
    adb('shell', 'input', 'keyevent', 'KEYCODE_BACK')
    time.sleep(1)
    snapshot('111-back-from-form')
    return {'opened': opened, 'editable_fields': len(fields)}


# Attendre la fin du changement de page et des dialogues système.
initial_launch=launch

def inspect(tree):
    own=[n for n in tree.iter('node') if n.get('package')==PKG]
    desc=' '.join((n.get('content-desc','')+' '+n.get('text','')) for n in own).lower()
    return dict(retry=bool(re.search('retry|try again|unavailable|check your connection|try once more',desc)),
        mk=bool(device_code_digest(desc.upper())), legacy_copy='copy code' in desc,
        pairing_card='device code' in desc, m3u='m3u' in desc, xtream='xtream' in desc,
        url='url' in desc or 'http://' in desc, source='source' in desc,
        edits=sum(n.get('class')=='android.widget.EditText' for n in own),
        temporary_six=bool(re.search(r'(?<!\d)(?:\d\s*){6}(?!\d)',desc)),
        android_dialog=any(n.get('package') in ['com.android.permissioncontroller','com.google.android.permissioncontroller'] for n in tree.iter('node')))

def dismiss(tree):
    for n in tree.iter('node'):
        if n.get('resource-id','').endswith((':id/permission_deny_button',':id/ok')) and n.get('package') in ['com.android.permissioncontroller','com.google.android.permissioncontroller','com.android.systemui']:
            press(n); return True
    return False

def press(n):
    x,y,r,b=map(int,re.findall(r'\d+',n.get('bounds','')))
    assert r>x and b>y
    adb('shell','input','tap',str((x+r)//2),str((y+b)//2))
    time.sleep(2)

def launch(label):
    tree,txt,component=initial_launch(label)
    for i in range(3):
        data=inspect(tree)
        if not dismiss(tree) and (data['retry'] or data['mk'] or data['temporary_six']): break
        time.sleep(2)
        tree=snapshot(f'{label}-settled-{i}')
    result['welcome_'+label]=inspect(tree)
    return tree,labels(tree),component

def check_form(tree):
    result['details']=[]
    for i in range(7):
        state=inspect(tree)
        result['details'].append(state)
        if dismiss(tree): pass
        elif state['edits'] or (state['url'] and state['source'] and not state['xtream']):
            # Interagir avec le champ et comparer la valeur sans soumettre ni importer.
            fields=[n for n in tree.iter('node') if n.get('class')=='android.widget.EditText' and n.get('package')==PKG]
            typed=False
            if fields:
                press(next((n for n in fields if 'url' in (n.get('content-desc','')+n.get('text','')).lower()),fields[0]))
                adb('shell','input','text','http://127.0.0.1:18999/offline.m3u')
                time.sleep(1)
                typed='offline.m3u' in labels(snapshot('111-check-text'))
                adb('shell','input','keyevent','KEYCODE_BACK')
            return {'opened':True,'editable_fields':len(fields),'local_test_text_visible':typed}
        elif state['m3u'] and state['xtream'] and i%2==0:
            choices=[n for n in tree.iter('node') if n.get('package')==PKG and 'm3u' in (n.get('text','')+n.get('content-desc','')).lower() and n.get('clickable')=='true']
            if choices: press(min(choices,key=lambda n:len(n.get('content-desc','')+n.get('text',''))))
            else: adb('shell','input','keyevent','KEYCODE_DPAD_CENTER')
        time.sleep(2)
        tree=snapshot(f'111-add-{i}')
    return {'opened':False}


try:
    adb('logcat', '-c')
    install = adb('install', '--no-streaming', os.environ['PREVIOUS_APK'], timeout=180)
    (OUT / '109-install.txt').write_text(install)
    if 'Success' not in install:
        raise RuntimeError('Installation 1.0.9 non confirmée')
    before_tree, before_text, _ = launch('109')
    before = package_state('109')
    if before['versionName'] != '1.0.9' or before['versionCode'] != '1795880004':
        raise RuntimeError('Version de départ incorrecte')
    before_code = device_code_digest(before_text)
    adb('shell', 'am', 'force-stop', PKG)
    updated = adb('install', '-r', '--no-streaming', os.environ['FINAL_APK'], timeout=180)
    (OUT / '111-install-update.txt').write_text(updated)
    if 'Success' not in updated:
        raise RuntimeError('La mise à jour Android a été refusée')
    after = package_state('111')
    if after['versionName'] != '1.0.11' or after['versionCode'] != '1795880015':
        raise RuntimeError('Version finale incorrecte')
    if before['userId'] != after['userId'] or before['firstInstallTime'] != after['firstInstallTime']:
        raise RuntimeError('L’identité de l’installation Android a changé')
    after_tree, after_text, component = launch('111')
    after_code = device_code_digest(after_text)
    if before_code and after_code and before_code != after_code:
        raise RuntimeError('Le code de l’appareil a changé pendant la mise à jour')
    form = check_form(after_tree)
    time.sleep(8)
    if not adb('shell', 'pidof', PKG).strip():
        raise RuntimeError('Processus disparu après utilisation')
    crash = adb('logcat', '-d', '-b', 'crash', '-v', 'brief')
    (OUT / 'crash-buffer.txt').write_text(crash)
    if re.search(r'Process: ' + re.escape(PKG) + r'[,\s]', crash):
        raise RuntimeError('Crash du package détecté')
    public = lambda state: {k: state[k] for k in ('versionName','versionCode')}
    result.update(passed=True, before=public(before), after=public(after),
                  same_installation=True, device_code_retained=(before_code == after_code) if before_code and after_code else None,
                  m3u_form=form,
                  boundaries='Aucune playlist, aucun enregistrement et aucune session IPTV réelle dans ce contrôle de mise à jour.')
except Exception as error:
    result['error_type'] = type(error).__name__
    raise
finally:
    (OUT / 'upgrade-smoke.json').write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    (OUT / 'android-runtime.txt').write_text(adb('logcat', '-d', '-v', 'brief', 'AndroidRuntime:E', '*:S', check=False))
    print(json.dumps(result, indent=2, ensure_ascii=False))

assert result["m3u_form"]["opened"], "Formulaire absent"
