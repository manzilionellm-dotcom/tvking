#!/usr/bin/env python3
"""Contrôle les octets du candidat interne, sans lui attribuer le statut Play."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import zipfile
from pathlib import Path

from native_alignment import verify_apk_native_alignment


def verify_optional_hardware_features(badging: str) -> None:
    """Exige les options matérielles de prepare_native.py dans l'APK assemblé."""
    expected = (
        'android.hardware.touchscreen',
        'android.software.leanback',
        'android.hardware.wifi',
        'android.hardware.wifi.direct',
        'android.hardware.faketouch',
    )
    # aapt2 indente les lignes placées sous « feature-group ». Ne pas les
    # ignorer : un tactile ou Wi-Fi obligatoire peut masquer l'app sur TV.
    declarations = re.findall(
        r"^[ \t]*uses-feature(-not-required)?:[ \t]+name='([^']+)'",
        badging,
        re.M,
    )
    required = {name for optional, name in declarations if not optional}
    optional = {name for optional, name in declarations if optional}
    implied = set(re.findall(
        r"^[ \t]*uses-implied-feature:[ \t]+name='([^']+)'",
        badging,
        re.M,
    ))
    for feature in expected:
        if feature in required or feature in implied:
            raise SystemExit('Fonction matérielle déclarée obligatoire : ' + feature)
    missing = [feature for feature in expected if feature not in optional]
    if missing:
        # L'absence d'une ligne obligatoire ne prouve pas required=false.
        # Vérifier chaque déclaration explicite après fusion du manifeste.
        raise SystemExit('Fonctions explicitement optionnelles absentes : ' + ', '.join(missing))


p = argparse.ArgumentParser()
p.add_argument('--apk', type=Path, required=True)
p.add_argument('--out', type=Path, required=True)
p.add_argument('--mission', type=Path, required=True)
p.add_argument('--build-tools', type=Path, required=True)
args = p.parse_args()
args.out.mkdir(parents=True, exist_ok=True)
recipe_path = args.mission / 'android-app/ci/mobile/emotion/consolidation/recipe.json'
recipe = json.loads(recipe_path.read_text())
qa = recipe['qa']
digest = hashlib.file_digest(args.apk.open('rb'), 'sha256').hexdigest()
def command(*argv):
    return subprocess.check_output([str(x) for x in argv], text=True, stderr=subprocess.STDOUT)
badging = command(args.build_tools/'aapt2', 'dump', 'badging', args.apk)
signature = command(args.build_tools/'apksigner', 'verify', '--verbose', '--print-certs', args.apk)
alignment = command(args.build_tools/'zipalign', '-c', '-P', '16', '-v', '4', args.apk)
# Garder le diagnostic réel même quand un contrôle arrête la recette.
(args.out/'badging.txt').write_text(badging)
(args.out/'signature.txt').write_text(signature)
(args.out/'zipalign.txt').write_text(alignment)
native_alignment = verify_apk_native_alignment(args.apk)
(args.out/'native-16k-alignment.json').write_text(json.dumps(native_alignment, indent=2)+'\n')
if not native_alignment['elf64Bit16kAlignment']:
    raise SystemExit('Segments ELF 64 bits incompatibles avec les pages de 16 Ko ; voir native-16k-alignment.json')
for expected in ["name='"+qa['package']+"' versionCode='"+str(qa['versionCode'])+"' versionName='"+qa['versionName']+"'",
                 "application-label:'Emotion TV'", "targetSdkVersion:'36'"]:
    if expected not in badging:
        raise SystemExit('Identité ou compatibilité du candidat interne incorrecte : ' + expected)
# Les versions récentes d'aapt2 nomment ce champ minSdkVersion ; les anciennes
# utilisent sdkVersion. Dans les deux cas, vérifier la valeur complète.
if not re.search(r"^(?:minSdkVersion|sdkVersion):'24'$", badging, re.M):
    raise SystemExit('Niveau Android minimum différent de 24')
for launcher in ('launchable-activity', 'leanback-launchable-activity'):
    if not re.search(r"^"+launcher+r":[ \t]+name='[^']+'", badging, re.M):
        raise SystemExit('Lanceur absent : ' + launcher)
certificate = re.search(r'Signer #1 certificate SHA-256 digest: ([0-9a-f]{64})', signature)
if not certificate or 'CN=Android Debug' not in signature:
    raise SystemExit('Signature interne inattendue ; aucune clé officielle ne doit être utilisée ici')
verify_optional_hardware_features(badging)
with zipfile.ZipFile(args.apk) as archive:
    if archive.testzip():
        raise SystemExit('Archive APK altérée')
    names = archive.namelist()
    forbidden = [name for name in names if name.lower().endswith(('.jks','.keystore','.p12','.pfx','.pem','.key'))
                 or Path(name).name == '.env']
    if forbidden:
        raise SystemExit('Fichier de secret ou signature inattendu dans APK')
    markers = (b'QA Witness A', b'QA Witness B', b'EMOTION_SYNTHETIC_SECRET_MARKER', b'/emotion-authorized.m3u')
    for name in names:
        if name.endswith(('.so','.dex','.json','.dart','.m3u','.m3u8')):
            data = archive.read(name)
            if any(marker in data for marker in markers):
                raise SystemExit('Mire de test présente dans le candidat : ' + name)
    for abi in ('armeabi-v7a','arm64-v8a','x86_64'):
        if f'lib/{abi}/libapp.so' not in names or f'lib/{abi}/libflutter.so' not in names:
            raise SystemExit('ABI manquante : ' + abi)
    if any('assets/flutter_assets/assets/emotion/'+name not in names for name in ('mark.png','wordmark.png','tmdb-logo.png')):
        raise SystemExit('Identité Emotion incomplète')
recipe_root = args.mission / 'android-app/ci/mobile'
patches = {name: hashlib.sha256((recipe_root/name).read_bytes()).hexdigest() for name in recipe['patches']}
source = command('git', '-C', args.mission, 'rev-parse', 'HEAD').strip()
result = {'file': args.apk.name, 'bytes': args.apk.stat().st_size, 'sha256': digest,
          'package': qa['package'], 'versionName': qa['versionName'], 'versionCode': qa['versionCode'],
          'label': qa['label'], 'sourceCommit': source, 'runId': os.environ.get('GITHUB_RUN_ID'),
          'certificateSha256': certificate.group(1), 'signatureKind': 'Android Debug — internal QA only',
          'official': False, 'distribution': qa['distribution'],
          'playIdentityVerified': False, 'playSubmissionPerformed': False,
          'recipeSha256': hashlib.sha256(recipe_path.read_bytes()).hexdigest(), 'patches': patches,
          'targetSdk': 36, 'minSdk': 24, 'abis': ['armeabi-v7a','arm64-v8a','x86_64'],
          'zip16kAlignment': True, 'elf64Bit16kAlignment': True,
          'native64BitLibrariesChecked': native_alignment['checked64BitLibraries'],
          'nativeAlignmentCheckerSha256': native_alignment['checkerSha256'],
          'runtime16kPageSizeTested': False,
          'secretScan': 'Known private key formats and synthetic fixture markers absent; not proof of all possible secrets'}
(args.out/'build.json').write_text(json.dumps(result, indent=2)+'\n')
(args.out/'SHA256SUMS.txt').write_text(digest+'  '+args.apk.name+'\n')
print(json.dumps({key: result[key] for key in ('sha256','sourceCommit','package','versionName','official','distribution')}))
