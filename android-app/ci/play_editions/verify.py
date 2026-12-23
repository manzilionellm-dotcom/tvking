#!/usr/bin/env python3
"""Contrôle le manifeste FUSIONNÉ du bundle et écrit sa provenance publique."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from prepare import (A, CAST_KEY, CAST_SERVICE, EDITION_KEY, LABELS, PACKAGES,
                     RESTRICTED_RESIZABILITY, version_for)


def verify_manifest(source, edition):
    root = ET.fromstring(source)
    app = root.find('application')
    activity = next(x for x in app.findall('activity')
                    if x.get(A + 'name', '').endswith('MainActivity'))
    assert root.get('package') == PACKAGES[edition], 'Mauvais package'
    code, name = version_for(edition)
    assert root.get(A + 'versionCode') == str(code), 'Mauvais code Play'
    assert root.get(A + 'versionName') == name, 'Mauvaise version'
    sdk = root.find('uses-sdk')
    assert sdk.get(A + 'minSdkVersion') == '24'
    assert int(sdk.get(A + 'targetSdkVersion')) >= 36
    assert app.get(A + 'label') == LABELS[edition]
    metadata = {x.get(A + 'name'): x.get(A + 'value') for x in app.findall('meta-data')}
    capability = 'mobile' if edition == 'handset' else edition
    assert metadata.get(EDITION_KEY) == capability, 'Édition native absente'
    permissions = {x.get(A + 'name') for x in root.findall('uses-permission')}
    assert 'android.permission.REQUEST_INSTALL_PACKAGES' not in permissions
    features = {x.get(A + 'name'): x.get(A + 'required', 'true') for x in root.findall('uses-feature')}
    assert features['android.software.leanback'] == str(edition == 'tv').lower()
    assert features['android.hardware.touchscreen'] == str(capability == 'mobile').lower()
    categories = {x.get(A + 'name') for x in activity.findall('intent-filter/category')}
    assert ('android.intent.category.LEANBACK_LAUNCHER' in categories) == (capability != 'mobile')
    assert 'android.intent.category.LAUNCHER' in categories, 'Launcher téléphone absent'
    if edition in ('auto', 'handset'):
        assert activity.get(A + 'screenOrientation') is None, 'Orientation téléphone verrouillée'
        assert all(p.get(A + 'name') != RESTRICTED_RESIZABILITY for p in app.findall('property')), \
            'Restriction TV de redimensionnement inattendue'
    if edition == 'auto':
        assert app.get(A + 'banner'), 'Bannière TV absente du paquet commun'
    if edition == 'handset':
        assert app.get(A + 'banner') is None, 'Bannière TV inattendue'
        assert all(c.get(A + 'name') != 'android.intent.category.LEANBACK_LAUNCHER'
                   for c in app.findall('./*/intent-filter/category')), 'Launcher TV inattendu'
    assert activity.get(A + 'supportsPictureInPicture') == str(edition != 'tv').lower()
    services = {x.get(A + 'name') for x in app.findall('service')}
    assert (CAST_KEY in metadata) == (edition != 'tv'), 'Configuration Cast incorrecte'
    assert (CAST_SERVICE in services) == (edition != 'tv'), 'Service Cast incorrect'
    if edition == 'auto':
        # Contrôle du résultat de la fusion, y compris les ajouts des SDK.
        expected = {'FOREGROUND_SERVICE', 'FOREGROUND_SERVICE_DATA_SYNC',
                    'FOREGROUND_SERVICE_MEDIA_PLAYBACK'}
        assert {p.split('.')[-1] for p in permissions
                if p.startswith('android.permission.FOREGROUND_SERVICE')} == expected, 'Permissions FGS'
        assert not any(p.startswith('android.permission.READ_MEDIA_') for p in permissions), 'Médiathèque'
        typed = {}
        for service in app.findall('service'):
            kinds = service.get(A + 'foregroundServiceType')
            if not kinds:
                continue
            assert service.get(A + 'exported') == 'false', 'Service FGS exporté'
            # bundletool peut imprimer les flags sous forme numérique.
            typed[service.get(A + 'name')] = (int(kinds, 0) if kinds[0].isdigit()
                                               else set(kinds.split('|')))
        dvr = 'com.example.tv_king.dvr.ZunoDvrService'
        assert set(typed) == {dvr, CAST_SERVICE}, 'Service FGS inattendu'
        assert typed[dvr] in (3, {'dataSync', 'mediaPlayback'}), 'Types DVR'
        assert typed[CAST_SERVICE] in (2, {'mediaPlayback'}), 'Type Cast'
    return {'edition': edition, 'package': PACKAGES[edition], 'version_code': code,
            'version_name': name, 'cast_sender': edition != 'tv',
            'picture_in_picture': edition != 'tv',
            'sender_device_scope': 'handset-only' if edition != 'tv' else 'none',
            'min_sdk': 24}


def verify_dvr_bridge(bundle):
    # Ces clés transitent dans StandardMessageCodec et doivent survivre à
    # l'élimination du code mort sur chaque architecture du paquet commun.
    with zipfile.ZipFile(bundle) as archive:
        libraries = [name for name in archive.namelist()
                     if name.startswith('base/lib/') and name.endswith('/libapp.so')]
        assert libraries, 'Bibliothèque Flutter absente'
        for library in libraries:
            data = archive.read(library)
            for key in (b'recordingTap', b'startRecording', b'stopRecording', b'zuno/dvr'):
                assert key in data, f'Pont REC incomplet dans {library} : {key!r}'


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--edition', required=True, choices=PACKAGES)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--source-sha', required=True)
    args = parser.parse_args()
    report = verify_manifest(args.manifest.read_text(), args.edition)
    if args.edition == 'auto':
        verify_dvr_bridge(args.bundle)
    report.update(source_sha=args.source_sha,
                  sha256=hashlib.sha256(args.bundle.read_bytes()).hexdigest(),
                  file=args.bundle.name)
    args.bundle.with_suffix('.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
