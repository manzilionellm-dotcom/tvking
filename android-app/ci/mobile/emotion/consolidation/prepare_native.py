#!/usr/bin/env python3
"""Prépare un candidat INTERNE unique mobile/TV, jamais une identité Play supposée."""

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

root = Path(sys.argv[1]).resolve()
config = json.loads(Path(__file__).with_name('recipe.json').read_text())
qa = config['qa']
if qa['official'] or qa['distribution'] != 'internal-qa-only':
    raise SystemExit('Ce script ne produit que le candidat interne sans clé officielle')
if qa['package'] != 'com.manzilionellm.tvking.emotionreview3':
    raise SystemExit('Le package de revue existant doit être conservé')
gradle = root / 'android/app/build.gradle.kts'
text = gradle.read_text()
if re.findall(r'^\s*applicationId\s*=\s*"([^"]+)"', text, re.M) != ['com.manzilionellm.tvking']:
    raise SystemExit('Identité native initiale inattendue')
if 'signingConfigs.getByName("debug")' not in text:
    raise SystemExit('Une clé différente de la clé QA est présente : arrêt')
text = text.replace('applicationId = "com.manzilionellm.tvking"',
                    'applicationId = "' + qa['package'] + '"')
text, count = re.subn(r'targetSdk\s*=\s*[^\n]+', 'targetSdk = 36', text)
if count != 1:
    raise SystemExit('Niveau Android cible ambigu')
gradle.write_text(text)
manifest = root / 'android/app/src/main/AndroidManifest.xml'
ns = 'http://schemas.android.com/apk/res/android'
ET.register_namespace('android', ns)
ET.register_namespace('tools', 'http://schemas.android.com/tools')
tree = ET.parse(manifest)
app = tree.getroot().find('application')
if app is None or app.get(f'{{{ns}}}label') != 'Emotion TV':
    raise SystemExit('Appliquer la préparation native Emotion avant la consolidation')
activities = [node for node in app.findall('activity')
              if node.get(f'{{{ns}}}name', '').endswith('MainActivity')]
if len(activities) != 1:
    raise SystemExit('Activité Emotion ambiguë')
# Android TV garde son orientation naturelle ; Flutter autorise les deux
# orientations sur téléphone et choisit le paysage sur un appareil TV réel.
activities[0].attrib.pop(f'{{{ns}}}screenOrientation', None)
for name in ('android.software.leanback', 'android.hardware.touchscreen',
             'android.hardware.faketouch', 'android.hardware.wifi',
             'android.hardware.wifi.direct'):
    feature = next((node for node in tree.getroot().findall('uses-feature')
                    if node.get(f'{{{ns}}}name') == name), None)
    if feature is None:
        feature = ET.SubElement(tree.getroot(), 'uses-feature', {f'{{{ns}}}name': name})
    feature.set(f'{{{ns}}}required', 'false')
app.set(f'{{{ns}}}allowBackup', 'false')
tree.write(manifest, encoding='unicode')
print('Candidat interne Emotion mobile/TV préparé ; aucune identité Play établie.')
